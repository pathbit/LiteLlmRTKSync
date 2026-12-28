"""A credential only goes to the configured address, never to the target of a 3xx.

`urllib` resends the request headers to the target of a redirect, `Authorization`
included. The credential check (provider key) and single sign-on (client secret,
access_token) sent the credential in an ordinary header: the address only had to
answer 302 for it to reach a host nobody configured.

Now the provider key goes in a header that `urllib` does not pass on, and the
answer that came from another address proves nothing about it; single sign-on
does not follow redirects when it carries a credential, nor to an address without
TLS.

The two servers here are real ones, on loopback: the first redirects, the second
records what it received. Nothing is simulated on the request path.
"""

import json
import os
import threading
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from litellm_rtksync import credential_check, sso

FAKE_KEY = "sk-FAKE-provider-0000000000"
FAKE_SECRET = "Basic RkFLRS1jbGllbnRlOkZBS0Utc2VncmVkbw=="


class _Server:
    """HTTP server on loopback that records each request and answers what was agreed."""

    def __init__(self, status=200, target="", body=b"{}"):
        self.received = []
        owner = self

        class RecordingHandler(BaseHTTPRequestHandler):
            def _reply_once(self):
                size = int(self.headers.get("Content-Length") or 0)
                if size:
                    self.rfile.read(size)
                owner.received.append({
                    "method": self.command,
                    "path": self.path,
                    "authorization": self.headers.get("Authorization"),
                    "headers": " ".join(f"{name}: {value}" for name, value in self.headers.items()),
                })
                # A status that is a function answers according to the request that arrived.
                self.send_response(owner.status(self) if callable(owner.status) else owner.status)
                if owner.target:
                    self.send_header("Location", owner.target)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(owner.body)))
                self.end_headers()
                self.wfile.write(owner.body)

            do_GET = do_POST = _reply_once

            def log_message(self, *args):
                pass

        self.status, self.target, self.body = status, target, body
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), RecordingHandler)
        self.base = f"http://127.0.0.1:{self.http.server_address[1]}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close_server(self):
        self.http.shutdown()
        self.http.server_close()


class _WithTwoServers(unittest.TestCase):
    def setUp(self):
        self.other = _Server(body=json.dumps({"who": "other host"}).encode())
        self.configured = _Server(status=302, target=self.other.base + "/capture")
        self.addCleanup(self.other.close_server)
        self.addCleanup(self.configured.close_server)


class TestCredentialCheck(_WithTwoServers):
    def check_call(self, provider="in-house-provider"):
        return credential_check.check_api_key(
            provider, FAKE_KEY, base_url=self.configured.base + "/v1", timeout=5
        )

    def test_the_key_goes_to_the_configured_address_and_to_nobody_else(self):
        # "anthropic" sends the key in x-api-key, "gemini" in x-goog-api-key and the
        # others in Authorization: none of the three may follow the 3xx.
        for provider in ("in-house-provider", "anthropic", "gemini"):
            with self.subTest(provider=provider):
                self.configured.received.clear()
                self.other.received.clear()
                result = self.check_call(provider)

                self.assertEqual(len(self.configured.received), 1)
                self.assertIn(FAKE_KEY, self.configured.received[0]["headers"])
                for request in self.other.received:
                    self.assertNotIn(FAKE_KEY, request["headers"], "the key followed the redirect")
                self.assertEqual(result.state, credential_check.STATE_UNREACHABLE)
                self.assertEqual(result.detail, credential_check.REDIRECTED_DETAIL)

    def test_what_another_address_answers_never_judges_the_key(self):
        for other_status in (200, 401, 429):
            for status in (301, 302, 303, 307, 308):
                with self.subTest(status=status, other=other_status):
                    self.configured.status, self.other.status = status, other_status
                    self.assertEqual(self.check_call().state, credential_check.STATE_UNREACHABLE)

    def test_a_redirect_that_comes_back_to_the_configured_address_does_not_judge_the_key(self):
        """Round trip: the second request to the configured address already arrives without the key."""
        self.other.status, self.other.target = 302, self.configured.base + "/v1/models"
        for without_key_header in (200, 401):
            with self.subTest(without_key_header=without_key_header):
                self.configured.received.clear()
                self.configured.status = (
                    lambda request, without_key_header=without_key_header: 302 if request.headers.get("Authorization") else without_key_header
                )
                result = self.check_call()

                self.assertEqual(len(self.configured.received), 2, "the return reached the configured address")
                self.assertIsNone(self.configured.received[1]["authorization"])
                self.assertEqual(result.state, credential_check.STATE_UNREACHABLE)
                self.assertEqual(result.detail, credential_check.REDIRECTED_DETAIL)

    def test_an_answer_an_injected_sender_brings_from_another_address_does_not_judge_the_key(self):
        """The injected `opener` is not `urllib`: there only the response address says it came from elsewhere."""
        class ResponseFromAnotherAddress:
            status = 200

            def geturl(self):
                return "http://other.invalid/v1/models"

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        result = credential_check.check_api_key(
            "in-house-provider", FAKE_KEY, base_url="http://configured.invalid/v1",
            opener=lambda request, timeout=None: ResponseFromAnotherAddress(),
        )
        self.assertEqual(result.state, credential_check.STATE_UNREACHABLE)
        self.assertEqual(result.detail, credential_check.REDIRECTED_DETAIL)

    def test_a_redirect_that_is_not_followed_does_not_prove_the_key_either(self):
        """A POST does not follow 307/308: `urllib` hands back the 3xx itself."""
        self.configured.status = 307
        result = credential_check._execute(
            credential_check.urllib.request.Request(
                self.configured.base + "/v1/chat/completions", data=b"{}", method="POST"
            ),
            timeout=5,
        )
        self.assertEqual(result.state, credential_check.STATE_UNREACHABLE)
        self.assertEqual(result.detail, "HTTP 307")
        self.assertEqual(self.other.received, [])

    def test_an_answer_without_redirect_is_still_judged(self):
        self.configured.target = ""
        for status, state in ((200, credential_check.STATE_VALID), (401, credential_check.STATE_INVALID),
                               (429, credential_check.STATE_RATE_LIMITED)):
            with self.subTest(status=status):
                self.configured.status = status
                self.assertEqual(self.check_call().state, state)


class TestSingleSignOn(_WithTwoServers):
    def setUp(self):
        super().setUp()
        origins = unittest.mock.patch.dict(os.environ, {"OIDC_PRIVATE_ORIGINS": f"{self.configured.base},{self.other.base}"})
        origins.start()
        self.addCleanup(origins.stop)

    def test_the_client_secret_does_not_follow_a_redirect(self):
        with self.assertRaises(sso.SSOFailure) as failure:
            sso._http_request(
                self.configured.base + "/token",
                b"grant_type=authorization_code&code=FAKE",
                {"Authorization": FAKE_SECRET, "Content-Type": "application/x-www-form-urlencoded"},
                timeout=5,
            )

        self.assertIn("redirected (HTTP 302)", str(failure.exception))
        self.assertNotIn(FAKE_SECRET, str(failure.exception))
        self.assertEqual(len(self.configured.received), 1)
        self.assertEqual(self.other.received, [], "the client secret followed the redirect")

    def test_the_access_token_does_not_follow_a_redirect(self):
        with self.assertRaises(sso.SSOFailure):
            sso._http_request(
                self.configured.base + "/userinfo",
                headers={"Authorization": "Bearer FAKE-access-token"},
                timeout=5,
            )
        self.assertEqual(self.other.received, [], "the access_token followed the redirect")

    def test_a_redirect_to_an_address_without_tls_is_not_followed(self):
        self.configured.target = "http://provider.invalid/.well-known/openid-configuration"
        with self.assertRaises(sso.SSOFailure) as failure:
            sso._http_request(self.configured.base + "/.well-known/openid-configuration", timeout=5)
        self.assertIn("redirected (HTTP 302)", str(failure.exception))

    def test_a_document_behind_a_safe_redirect_is_still_read(self):
        """Without a credential and with a safe destination, the redirect still applies."""
        document = sso._http_request(self.configured.base + "/.well-known/openid-configuration", timeout=5)
        self.assertEqual(document, {"who": "other host"})
        self.assertIsNone(self.other.received[0]["authorization"])


if __name__ == "__main__":
    unittest.main()
