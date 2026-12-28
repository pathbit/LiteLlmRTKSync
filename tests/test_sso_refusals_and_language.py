"""Single sign-on defects found on the 1.1.0 release candidate.

An unreadable SAML response ends in the ordinary refusal, the ACS does not exist while single
sign-on is off, the SAML tab does not claim to be on while it is off, and "Test connection"
answers in the language of the interface.
"""

import base64
import http.client
import json
import os
import socket
import sys
import tempfile
import threading
import types
import unittest.mock
import urllib.error
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from litellm_rtksync import protection, session, sso
from litellm_rtksync.config import Settings
from litellm_rtksync.i18n import LANGUAGES, translate
from litellm_rtksync.logs import get_logger
from litellm_rtksync.resources import SSO_TEST_SCRIPT
from litellm_rtksync.render import esc, render_sso_modal
from litellm_rtksync.web import DashboardHandler, start_web

FORM = {"Content-Type": "application/x-www-form-urlencoded"}

# The environment of whoever runs the suite must not decide the result.
ENVIRONMENT = ("DATA_DIR", "SSO_DISABLED", "OIDC_CLIENT_SECRET", "DASHBOARD_RECOVERY_HASH")


class _Dashboard(unittest.TestCase):
    """A real dashboard on the loopback, with a throwaway preferences directory."""

    @classmethod
    def setUpClass(cls):
        cls.environment = {name: os.environ.pop(name, None) for name in ENVIRONMENT}
        cls.tmp = tempfile.TemporaryDirectory()
        cls.settings = Settings(
            litellm_url="http://proxy.invalid:4000", data_dir=cls.tmp.name,
            web_host="127.0.0.1", web_port=0, validate_credentials=False,
            cron_enabled=False,
        )
        recovery, _ = cls.settings.ensure_recovery_hash()
        cls.server = start_web(cls.settings, None)
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.prefs = cls.settings.get_prefs_path()
        cls.credential = f"admin:{recovery}"

    @classmethod
    def tearDownClass(cls):
        cls.server.cron_scheduler.stop()
        cls.server.shutdown()
        cls.server.server_close()
        DashboardHandler.last_cycle = {}
        DashboardHandler.cron_scheduler = None
        cls.tmp.cleanup()
        for name, value in cls.environment.items():
            if value is not None:
                os.environ[name] = value

    def setUp(self):
        os.environ.pop("SSO_DISABLED", None)
        self.reset_rate_limit()

    def tearDown(self):
        os.environ.pop("SSO_DISABLED", None)
        sso.save_config(self.prefs, {"enabled": ""})
        self.reset_rate_limit()

    @staticmethod
    def reset_rate_limit():
        protection.clear_after_success("127.0.0.1")
        protection.clear_after_success(protection.sso_key("127.0.0.1"))

    def post(self, path, body, headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=30)
        try:
            connection.request("POST", path, body=body, headers=headers)
            answer = connection.getresponse()
            return answer.status, answer.headers, answer.read().decode("utf-8")
        finally:
            connection.close()

    def turn_saml_on(self):
        self.assertTrue(sso.save_config(self.prefs, {
            "enabled": "saml",
            "base_url": self.base_url,
            "idp_entity_id": "https://idp.example.test/metadata",
            "idp_sso_url": "https://idp.example.test/sso",
            "idp_cert": "A" * 64,
            "allowed_domains": "example.test",
        }))

    def deliver(self, document):
        """Posts to the ACS a response to a request this dashboard really has pending."""
        request_id = sso.new_request_id()
        sso.register_pending(request_id)
        encoded = base64.b64encode((document % request_id).encode("utf-8")).decode("ascii")
        body = urllib.parse.urlencode({"SAMLResponse": encoded})
        return self.post("/sso/saml/acs", body, dict(FORM, Cookie="rtksync_lang=en"))

    def assert_refused(self, status, headers, page):
        self.assertEqual(status, 200)
        self.assertIn(esc(translate("sso.failed", "en")), page)
        for cookie in headers.get_all("Set-Cookie") or []:
            self.assertFalse(cookie.startswith(session.SESSION_COOKIE_NAME + "="), cookie)


class UnreadableSamlResponse(_Dashboard):
    def test_any_error_from_the_library_ends_in_the_ordinary_refusal(self):
        class BrokenAuth:
            def __init__(self, *args):
                pass

            def process_response(self, request_id=None):
                raise RuntimeError("raised inside the library")

        fake = types.ModuleType("onelogin.saml2.auth")
        fake.OneLogin_Saml2_Auth = BrokenAuth
        modules = {
            "onelogin": types.ModuleType("onelogin"),
            "onelogin.saml2": types.ModuleType("onelogin.saml2"),
            "onelogin.saml2.auth": fake,
        }
        with unittest.mock.patch.dict(sys.modules, modules), \
                unittest.mock.patch.object(sso, "saml_available", return_value=True):
            self.turn_saml_on()
            self.assert_refused(*self.deliver('<Response InResponseTo="%s"/>'))

    @unittest.skipUnless(sso.saml_available(), "python3-saml is not installed")
    def test_documents_the_library_cannot_read_end_in_the_ordinary_refusal(self):
        protocol = 'xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol"'
        documents = {
            "malformed XML": '<samlp:Response InResponseTo="%s"',
            "DTD": (
                '<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "x">]>'
                '<samlp:Response ' + protocol + ' InResponseTo="%s">&a;</samlp:Response>'
            ),
            "encrypted assertion": (
                '<samlp:Response ' + protocol + ' xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"'
                ' ID="_x" Version="2.0" InResponseTo="%s"><saml:EncryptedAssertion/></samlp:Response>'
            ),
        }
        self.turn_saml_on()
        for name, document in documents.items():
            with self.subTest(name):
                self.assert_refused(*self.deliver(document))


class AcsFollowsTheSsoSwitch(_Dashboard):
    def test_it_is_not_found_while_sso_is_off(self):
        status, _, _ = self.post("/sso/saml/acs", "SAMLResponse=eA%3D%3D", FORM)
        self.assertEqual(status, 404)

    def test_it_is_not_found_when_the_environment_switches_sso_off(self):
        with unittest.mock.patch.object(sso, "saml_available", return_value=True):
            self.turn_saml_on()
            os.environ["SSO_DISABLED"] = "1"
            status, _, _ = self.post("/sso/saml/acs", "SAMLResponse=eA%3D%3D", FORM)
        self.assertEqual(status, 404)


class SamlTabTellsTheState(unittest.TestCase):
    def test_it_says_active_only_while_saml_is_on(self):
        for lang in LANGUAGES:
            active = esc(translate("sso.saml_active_help", lang))
            inactive = esc(translate("sso.saml_off_help", lang))
            self.assertNotEqual(inactive, "sso.saml_off_help")
            for enabled, switched_off, expected, other in (
                ("1", False, active, inactive),
                ("0", False, inactive, active),
                ("1", True, inactive, active),
            ):
                with self.subTest(lang=lang, enabled=enabled, switched_off=switched_off):
                    page = render_sso_modal({
                        "config": {"saml_enabled": enabled},
                        "saml_available": True,
                        "disabled_by_env": switched_off,
                    }, lang)
                    self.assertIn(expected, page)
                    self.assertNotIn(other, page)


class _Discovery(BaseHTTPRequestHandler):
    """An issuer whose path says what is wrong with its discovery document."""

    def do_GET(self):
        kind = self.path.strip("/").split("/")[0]
        origin = f"http://127.0.0.1:{self.server.server_port}"
        document = {
            "issuer": f"{origin}/{kind}",
            "authorization_endpoint": f"{origin}/authorize",
            "token_endpoint": f"{origin}/token",
            "userinfo_endpoint": f"{origin}/userinfo",
        }
        if kind == "other":
            document["issuer"] = f"{origin}/someone-else"
        elif kind == "incomplete":
            del document["token_endpoint"]
        body = b"<html></html>" if kind == "page" else json.dumps(document).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class ConnectionTestLanguage(_Dashboard):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.idp = ThreadingHTTPServer(("127.0.0.1", 0), _Discovery)
        cls.idp.daemon_threads = True
        threading.Thread(target=cls.idp.serve_forever, daemon=True).start()
        cls.issuers = f"http://127.0.0.1:{cls.idp.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.idp.shutdown()
        cls.idp.server_close()
        super().tearDownClass()

    def ask(self, route, payload, lang):
        self.reset_rate_limit()
        basic = base64.b64encode(self.credential.encode("utf-8")).decode("ascii")
        status, _, text = self.post(route, json.dumps(payload), {
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/json",
            "Cookie": f"rtksync_lang={lang}",
        })
        self.assertEqual(status, 200, text)
        return json.loads(text)["message"]

    def assert_follows_the_language(self, route, payload, expected):
        answers = []
        for lang in LANGUAGES:
            with self.subTest(route=route, payload=payload, lang=lang):
                answer = self.ask(route, payload, lang)
                self.assertTrue(answer.startswith(expected(lang)), answer)
                self.assertNotIn("sso.test", answer)
                answers.append(answer)
        self.assertEqual(len(set(answers)), len(LANGUAGES), answers)

    def test_oidc_refusals_and_success(self):
        origins = unittest.mock.patch.dict(os.environ, {"OIDC_PRIVATE_ORIGINS": self.issuers})
        origins.start()
        self.addCleanup(origins.stop)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            closed = f"http://127.0.0.1:{probe.getsockname()[1]}"

        def failure(key, **params):
            return lambda lang: translate(
                "sso.test_discovery_failed", lang, detail=translate(key, lang, **params)
            )

        for issuer, expected in (
            ("", lambda lang: translate("sso.test_issuer_missing", lang)),
            ("https://idp.example.test/?a=1", lambda lang: translate("sso.test_issuer_invalid", lang)),
            ("http://idp.example.test", lambda lang: translate("sso.test_issuer_insecure", lang)),
            (closed, failure("sso.test_provider_unreachable", detail="")),
            (self.issuers + "/page", failure("sso.test_provider_not_json")),
            (self.issuers + "/other", failure("sso.test_document_other_issuer")),
            (self.issuers + "/incomplete",
             failure("sso.test_endpoint_missing", endpoint="token_endpoint")),
            (self.issuers + "/fine", lambda lang: translate("sso.test_oidc_ok", lang)),
        ):
            self.assert_follows_the_language("/api/sso/test-oidc", {"issuer": issuer}, expected)

    def test_saml_refusals(self):
        complete = {
            "idp_entity_id": "https://idp.example.test/metadata",
            "idp_sso_url": "https://idp.example.test/sso",
        }
        for payload, key in (
            ({}, "sso.test_entity_id_missing"),
            ({"idp_entity_id": "x"}, "sso.test_sso_url_missing"),
            ({"idp_entity_id": "x", "idp_sso_url": "http://idp.example.test"},
             "sso.test_sso_url_insecure"),
            (complete, "sso.test_cert_missing"),
            (dict(complete, idp_cert="short"), "sso.test_cert_short"),
            (dict(complete, idp_cert="!" * 64), "sso.test_cert_not_base64"),
        ):
            self.assert_follows_the_language(
                "/api/sso/test-saml", payload, lambda lang, key=key: translate(key, lang)
            )

    def test_saml_last_answer(self):
        payload = {
            "idp_entity_id": "https://idp.example.test/metadata",
            "idp_sso_url": "https://idp.example.test/sso",
            "idp_cert": base64.b64encode(b"A" * 64).decode("ascii"),
        }
        key = "sso.test_saml_ok" if sso.saml_available() else "sso.test_saml_library_missing"
        self.assert_follows_the_language(
            "/api/sso/test-saml", payload, lambda lang: translate(key, lang)
        )

    def test_the_button_script_takes_its_words_from_the_page(self):
        for lang in LANGUAGES:
            page = render_sso_modal({"saml_available": True}, lang)
            for name, key in (
                ("testing", "sso.testing"),
                ("failed", "sso.test_failed"),
                ("bad-response", "sso.test_bad_response"),
                ("network-error", "sso.test_network_error"),
            ):
                with self.subTest(lang=lang, name=name):
                    attribute = f'data-{name}="{esc(translate(key, lang))}"'
                    self.assertEqual(page.count(attribute), 2, attribute)
                    self.assertIn(f"getAttribute('data-{name}')", SSO_TEST_SCRIPT)
        for word in ("Testando", "Falha", "Erro"):
            self.assertNotIn(word, SSO_TEST_SCRIPT)


class IssuerThatDoesNotResolve(_Dashboard):
    def test_the_start_route_logs_why_it_refused(self):
        self.assertTrue(sso.save_config(self.prefs, {
            "enabled": "oidc",
            "base_url": self.base_url,
            "issuer": "https://idp.invalid",
            "client_id": "dashboard",
            "allowed_domains": "example.test",
        }))
        sso.forget_discoveries()
        self.addCleanup(sso.forget_discoveries)
        unresolved = urllib.error.URLError("Name or service not known")
        with unittest.mock.patch.dict(os.environ, {"OIDC_CLIENT_SECRET": "placeholder"}), \
                unittest.mock.patch.object(sso, "_http_request", side_effect=unresolved), \
                self.assertLogs(get_logger(), "WARNING") as logged:
            connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=30)
            try:
                connection.request("GET", "/sso/oidc/start")
                answer = connection.getresponse()
                page = answer.read().decode("utf-8")
            finally:
                connection.close()
        self.assertEqual(answer.status, 200)
        self.assertIn('name="password"', page)
        refusals = [line for line in logged.output if "[SSO] flow refused" in line]
        self.assertEqual(len(refusals), 1, logged.output)
        self.assertIn("discovery", refusals[0])


if __name__ == "__main__":
    unittest.main()
