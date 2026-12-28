"""The dashboard session: a signed cookie, with a deadline, that cannot be forged.

The dashboard started with Basic Auth only. The dialog the browser opens for it
is ITS window, not our page: it cannot be translated, it cannot be styled, it has
no logout, and any tool that drives a browser stops there, because there is no
HTML field to fill in. The form solves all four — and Basic Auth is still
accepted, because it is what makes `curl` and monitoring work without a session.
"""

import threading
import time
import unittest.mock
from concurrent.futures import ThreadPoolExecutor

from litellm_rtksync import session


class SessionCookie(unittest.TestCase):
    def test_issued_cookie_identifies_who_signed_in(self):
        value = session.issue_session("admin")
        self.assertEqual(session.session_user(value), "admin")

    def test_credential_change_invalidates_older_sessions(self):
        sessions = [session.issue_session("admin"), session.issue_session("sso:operator@example.test")]
        session.invalidate_sessions()
        for previous_session in sessions:
            self.assertIsNone(session.session_user(previous_session))
        self.assertEqual(session.session_user(session.issue_session("admin")), "admin")

    def test_tampered_cookie_is_rejected(self):
        """Changing the user inside the cookie has to invalidate the signature."""
        value = session.issue_session("admin")
        body, _, signature = value.rpartition(".")
        forged_cookie = body[:-4] + "AAAA." + signature
        self.assertIsNone(session.session_user(forged_cookie))

    def test_swapped_signature_is_rejected(self):
        value = session.issue_session("admin")
        body, _, _ = value.rpartition(".")
        self.assertIsNone(session.session_user(body + "." + "0" * 64))

    def test_expired_cookie_is_rejected(self):
        """Issued in the past, with the deadline already run out."""
        old = session.issue_session("admin", now=time.time() - session.SESSION_TTL_SECONDS - 60)
        self.assertIsNone(session.session_user(old))

    def test_garbage_does_not_break_verification(self):
        for entry in ("", "no-dot", "a.b", "...", "x" * 200):
            self.assertIsNone(session.session_user(entry))

    def test_cookie_is_hidden_from_page_scripts(self):
        """HttpOnly and SameSite are what prevent theft through XSS and through another site."""
        header = session.set_cookie_header("anything")
        self.assertIn("HttpOnly", header)
        self.assertIn("SameSite=Strict", header)
        self.assertIn("Path=/", header)

    def test_logout_clears_the_cookie(self):
        self.assertIn("Max-Age=0", session.clear_cookie_header())

    def test_reads_the_cookie_among_others(self):
        value = session.issue_session("admin")
        raw_bytes = f"theme=dark; {session.SESSION_COOKIE_NAME}={value}; language=pt"
        self.assertEqual(session.session_from_header(raw_bytes), value)
        self.assertEqual(session.session_from_header("other=1"), "")

    def test_cookie_name_belongs_to_this_product(self):
        """Three dashboards on the same 127.0.0.1 share the cookie space.

        Cookies are not separated by port: a generic name would make signing in to one
        dashboard drop the session of the other two.
        """
        self.assertTrue(session.SESSION_COOKIE_NAME.startswith("litellmrtksync"))

    def test_logout_clears_cookie_with_past_date(self):
        header = session.clear_cookie_header()
        self.assertIn("Max-Age=0", header)
        self.assertIn("Expires=Thu, 01 Jan 1970 00:00:00 GMT", header)

    def test_logout_clears_state_cookie_with_past_date(self):
        header = session.clear_state_cookie_header()
        self.assertIn("Max-Age=0", header)
        self.assertIn("Expires=Thu, 01 Jan 1970 00:00:00 GMT", header)

    def test_secure_header_includes_secure(self):
        header = session.set_cookie_header("anything", secure=True)
        self.assertIn("; Secure", header)
        insecure_header = session.set_cookie_header("anything", secure=False)
        self.assertNotIn("Secure", insecure_header)

    def test_secure_clear_includes_secure(self):
        header = session.clear_cookie_header(secure=True)
        self.assertIn("; Secure", header)
        insecure_header = session.clear_cookie_header(secure=False)
        self.assertNotIn("Secure", insecure_header)

    def test_secure_state_includes_secure(self):
        header = session.set_state_cookie_header("anything", secure=True)
        self.assertIn("; Secure", header)
        clear_header = session.clear_state_cookie_header(secure=True)
        self.assertIn("; Secure", clear_header)
        insecure_header = session.set_state_cookie_header("anything", secure=False)
        self.assertNotIn("Secure", insecure_header)

    def test_signature_is_bound_to_cookie_name(self):
        """A cookie issued for one product cannot be accepted by another."""
        import hmac
        value = session.issue_session("admin")
        self.assertEqual(session.session_user(value), "admin")
        body, _, _ = value.rpartition(".")
        other_signature = hmac.new(
            session._SECRET,
            b"session|other_session_cookie|" + body.encode("utf-8"),
            "sha256",
        ).hexdigest()
        other_token = f"{body}.{other_signature}"
        self.assertIsNone(session.session_user(other_token))


class PendingSSO(unittest.TestCase):
    def setUp(self):
        session.invalidate_sessions()
        self.addCleanup(session.invalidate_sessions)

    def test_cookie_contains_only_an_opaque_identifier_and_signature(self):
        flow = {"state": "state-marker", "nonce": "nonce-marker", "verifier": "private-pkce-marker"}
        value = session.issue_sso_state(**flow)
        header = session.set_state_cookie_header(value, secure=True)
        self.assertRegex(value, r"^[0-9a-f]{64}\.[0-9a-f]{64}$")
        self.assertNotEqual(value, session.issue_sso_state(**flow))
        for field in flow.values():
            self.assertNotIn(field, header)
        for flag in ("HttpOnly", "Secure", "Path=/sso/", "SameSite=Lax", "Max-Age=600"):
            self.assertIn(flag, header)
        self.assertEqual(session.read_sso_state(value), flow)
        self.assertIsNone(session.read_sso_state(value))

    def test_tampering_cannot_spend_another_flow(self):
        first = session.issue_sso_state("first", "nonce", "verifier")
        second = session.issue_sso_state("second", "nonce", "verifier")
        identifier, _ = first.split(".")
        _, signature = second.split(".")
        self.assertIsNone(session.read_sso_state(f"{identifier}.{signature}"))
        self.assertIsNone(session.read_sso_state(f"{identifier}.{session._sign(identifier)}"))
        self.assertEqual(session.read_sso_state(first)["state"], "first")
        self.assertEqual(session.read_sso_state(second)["state"], "second")

    def test_two_callbacks_cannot_both_consume_the_same_flow(self):
        cookie = session.issue_sso_state("state", "nonce", "verifier")
        ready = threading.Barrier(2)

        def callback():
            ready.wait(timeout=5)
            return session.read_sso_state(cookie)

        with ThreadPoolExecutor(max_workers=2) as pool:
            calls = [pool.submit(callback) for _ in range(2)]
        self.assertEqual(sum(call.result() is not None for call in calls), 1)

    def test_expiry_and_invalidation_discard_pending_flows(self):
        expired = session.issue_sso_state("state", "nonce", "verifier", now=100)
        self.assertIsNone(session.read_sso_state(expired, now=100 + session.STATE_TTL_SECONDS))
        self.assertFalse(session._pending_sso)
        pending = session.issue_sso_state("state", "nonce", "verifier")
        session.invalidate_sessions()
        self.assertFalse(session._pending_sso)
        self.assertIsNone(session.read_sso_state(pending))

    def test_pending_flows_are_bounded_and_expired_entries_are_pruned(self):
        with unittest.mock.patch.object(session, "PENDING_SSO_LIMIT", 2):
            cookies = [session.issue_sso_state(str(i), "nonce", "verifier", now=i) for i in range(3)]
            self.assertEqual(len(session._pending_sso), 2)
            self.assertIsNone(session.read_sso_state(cookies[0], now=3))
            self.assertEqual(session.read_sso_state(cookies[1], now=3)["state"], "1")
            session.issue_sso_state("fresh", "nonce", "verifier", now=1000)
            self.assertEqual(len(session._pending_sso), 1)


if __name__ == "__main__":
    unittest.main()
