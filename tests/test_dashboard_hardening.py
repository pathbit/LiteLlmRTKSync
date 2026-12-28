"""What the dashboard refuses, limits or keeps quiet about so as not to help outsiders.

Each class covers a defect that was reproduced before being fixed:

- the Basic door did not go through the form's attempt cap;
- a POST body was read without a cap, before any credential, and a stalled
  connection never expired;
- switching language returned in `Location` whatever came in `Referer`;
- an API key with a line break came out whole in the error text;
- a name with a line break created a fake line in the log file;
- the preference database, which holds the password hash, was born readable by
  everyone;
- the wrong user got an answer dozens of times faster than the right one;
- login screen challenges piled up without limit;
- federated access accepted `id_token` and `userinfo` both without `sub`;
- the session of someone who signed in through the provider stayed valid after
  the person left the allowlist.

The modules are the same in all three synchronizers; so is this file, except for
the import line.
"""

import base64
import email.message
import http.client
import io
import logging
import os
import socket
import sqlite3
import stat
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
from http.server import ThreadingHTTPServer

from litellm_rtksync import auth, credential_check, logs, prefs, protection, session, sso, web

PASSWORD = "Right-Password-9!"
SECRET = "sk-SECRET-THAT-MUST-NOT-APPEAR"


class _Settings:
    """Only what the routes exercised here ask for, and the count of the checks."""

    def __init__(self, folder: str):
        self.folder = folder
        self.check_calls = 0

    def verify_credentials(self, user: str, password: str) -> bool:
        self.check_calls += 1
        return user == "operator" and password == PASSWORD

    def get_prefs_path(self) -> str:
        return os.path.join(self.folder, prefs.PREFS_FILE_NAME)

    def get_auth_file_path(self) -> str:
        return os.path.join(self.folder, ".dashboard_auth.json")

    def get_sso_secret_path(self) -> str:
        return self.folder


def handler(config, headers=None, address="198.51.100.1", body=b"", path="/api/status"):
    """A handler with no socket: it reads from one buffer and answers into another."""
    h = web.DashboardHandler.__new__(web.DashboardHandler)
    h.settings = config
    h.headers = email.message.Message()
    for name, value in (headers or {}).items():
        h.headers[name] = value
    h.path = path
    h.command = "POST"
    h.request_version = "HTTP/1.1"
    h.requestline = f"POST {path} HTTP/1.1"
    h.client_address = (address, 50000)
    h.rfile = io.BytesIO(body)
    h.wfile = io.BytesIO()
    h.close_connection = True
    h._sso_config_cache = None
    return h


def response(h):
    """(code, headers) of what the handler wrote."""
    raw = h.wfile.getvalue()
    line, _, rest = raw.partition(b"\r\n")
    return int(line.split()[1]), http.client.parse_headers(io.BytesIO(rest))


def basic(user: str, password: str) -> dict:
    par = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {par}"}


class _WithTempFolder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config = _Settings(folder.name)

    def address(self, final: int) -> str:
        """An address just for this test, forgotten by the throttle when it ends."""
        address = f"203.0.113.{final}"
        for key in (address, protection.basic_key(address)):
            protection.clear_after_success(key)
            self.addCleanup(protection.clear_after_success, key)
        return address


class TestBasicPortIsThrottled(_WithTempFolder):
    def test_ten_refused_passwords_close_the_door_even_for_the_right_one(self):
        address = self.address(1)
        for attempt in range(protection.ATTEMPTS_PER_WINDOW):
            h = handler(self.config, basic("operator", f"wrong-{attempt}"), address)
            self.assertFalse(h.require_auth())
            self.assertEqual(response(h)[0], 401, attempt)

        checked = self.config.check_calls
        for password in ("one-more-wrong", PASSWORD):
            with self.subTest(right_password=password == PASSWORD):
                h = handler(self.config, basic("operator", password), address)
                self.assertFalse(h.require_auth())
                code, headers = response(h)
                self.assertEqual(code, 429)
                self.assertGreaterEqual(int(headers["Retry-After"]), 1)
        # With the window used up the password is not even checked: the answer to the
        # right password must not differ from the answer to the wrong one.
        self.assertEqual(self.config.check_calls, checked)

    def test_the_right_password_never_uses_up_the_window(self):
        address = self.address(2)
        for _ in range(protection.ATTEMPTS_PER_WINDOW * 5):
            h = handler(self.config, basic("operator", PASSWORD), address)
            self.assertTrue(h.check_auth())
            self.assertEqual(h.authenticated_user, "operator")
        self.assertEqual(protection.window_exhausted(address), (False, 0))

    def test_a_request_without_a_credential_is_not_an_attempt(self):
        address = self.address(3)
        for headers in ({}, {"Authorization": "Bearer anything"}, {"Authorization": "Basic %%%"}):
            for _ in range(protection.ATTEMPTS_PER_WINDOW * 2):
                h = handler(self.config, headers, address)
                self.assertFalse(h.require_auth())
                self.assertEqual(response(h)[0], 401)
        self.assertEqual(protection.window_exhausted(protection.basic_key(address)), (False, 0))
        self.assertTrue(handler(self.config, basic("operator", PASSWORD), address).check_auth())

    def test_each_door_has_its_own_window(self):
        """A script with the old password does not lock the form, and vice versa."""
        via_basic = self.address(4)
        for attempt in range(protection.ATTEMPTS_PER_WINDOW):
            handler(self.config, basic("operator", f"wrong-{attempt}"), via_basic).check_auth()
        self.assertTrue(protection.window_exhausted(protection.basic_key(via_basic))[0])
        self.assertEqual(protection.register_attempt(via_basic), (True, 0))

        via_form = self.address(5)
        for _ in range(protection.ATTEMPTS_PER_WINDOW + 1):
            protection.register_attempt(via_form)
        h = handler(self.config, basic("operator", PASSWORD), via_form)
        self.assertTrue(h.require_auth())

    def test_the_window_opens_again_when_the_attempts_age_out(self):
        address = self.address(6)
        start = time.time()
        for _ in range(protection.ATTEMPTS_PER_WINDOW):
            protection.register_attempt(address, now=start)
        exhausted, retry_after = protection.window_exhausted(address, now=start + 10)
        self.assertTrue(exhausted)
        self.assertEqual(retry_after, protection.WINDOW_SECONDS - 10 + 1)
        self.assertEqual(
            protection.window_exhausted(address, now=start + protection.WINDOW_SECONDS + 1),
            (False, 0),
        )

    def test_requests_in_parallel_do_not_get_past_the_ceiling(self):
        """Asking and recording the failure are one step, or the cap is the number of open connections."""
        address = self.address(9)
        parallel = protection.ATTEMPTS_PER_WINDOW * 4
        start_barrier = threading.Barrier(parallel)
        check = self.config.verify_credentials

        def slow_check(user: str, password: str) -> bool:
            # The time of one password derivation: that is when the other requests got through.
            time.sleep(0.05)
            return check(user, password)

        self.config.verify_credentials = slow_check

        def request(number: int) -> None:
            h = handler(self.config, basic("operator", f"wrong-{number}"), address)
            start_barrier.wait(timeout=10)
            h.check_auth()

        threads = [threading.Thread(target=request, args=(number,)) for number in range(parallel)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertEqual(self.config.check_calls, protection.ATTEMPTS_PER_WINDOW)
        self.assertTrue(protection.window_exhausted(protection.basic_key(address))[0])

    def test_a_refusal_on_this_door_does_not_burden_the_form(self):
        """The form's delay and challenge belong to whoever fails on the form."""
        address = self.address(10)
        for _ in range(protection.FAILURES_BEFORE_CHALLENGE):
            self.assertFalse(handler(self.config, basic("operator", "wrong"), address).check_auth())
        self.assertFalse(protection.needs_challenge(address))
        self.assertEqual(protection.failure_delay(address), 0)

    def test_a_refusal_leaves_a_line_in_the_log_without_user_or_password(self):
        address = self.address(7)
        with self.assertLogs(logs.get_logger(), level="WARNING") as captured:
            handler(self.config, basic("typed-user", "typed-password"), address).check_auth()
        # One refusal, two lines: the current words and those of releases up to 1.1.0.
        self.assertEqual(len(captured.output), 2)
        for line in captured.output:
            self.assertIn("[LOGIN]", line)
            self.assertIn(address, line)
            self.assertNotIn("typed-user", line)
            self.assertNotIn("typed-password", line)

    def test_a_refusal_on_the_form_leaves_a_line_too(self):
        address = self.address(8)
        body = b"username=typed-user&password=typed-password"
        h = handler(self.config, {"Content-Length": str(len(body))}, address, body, "/login")
        with self.assertLogs(logs.get_logger(), level="WARNING") as captured:
            h.handle_login()
        self.assertEqual(response(h)[0], 200)
        # One refusal, two lines: the current words and those of releases up to 1.1.0.
        self.assertEqual(len(captured.output), 2)
        for line in captured.output:
            self.assertIn("[LOGIN]", line)
            self.assertIn(address, line)
            self.assertNotIn("typed", line)


class TestPostBody(_WithTempFolder):
    def test_a_body_within_the_cap_is_read_whole(self):
        body = b"lang=pt&x=" + b"a" * 5000
        h = handler(self.config, {"Content-Length": str(len(body))}, body=body)
        self.assertEqual(h.read_body(), body)
        self.assertEqual(h.wfile.getvalue(), b"")

    def test_no_length_is_an_empty_body(self):
        h = handler(self.config, body=b"never read")
        self.assertEqual(h.read_body(), b"")
        self.assertEqual(h.rfile.tell(), 0)

    def test_a_body_over_the_cap_is_refused_without_being_read(self):
        h = handler(
            self.config, {"Content-Length": str(web.DashboardHandler.BODY_LIMIT + 1)}, body=b"x" * 64
        )
        h.close_connection = False
        self.assertIsNone(h.read_body())
        self.assertEqual(response(h)[0], 413)
        self.assertEqual(h.rfile.tell(), 0)
        self.assertTrue(h.close_connection)

    def test_a_length_that_is_not_a_size_is_refused(self):
        for size in ("-1", "-5000", "abc", "1e9", "0x10", "+7", "1_0", "7 7", "7,7", "²"):
            with self.subTest(size=size):
                h = handler(self.config, {"Content-Length": size}, body=b"x" * 64)
                self.assertIsNone(h.read_body())
                self.assertEqual(response(h)[0], 400)
                self.assertEqual(h.rfile.tell(), 0)

    def test_the_cap_leaves_room_for_every_form_of_the_panel(self):
        self.assertGreaterEqual(web.DashboardHandler.BODY_LIMIT, 256 * 1024)
        self.assertLessEqual(web.DashboardHandler.BODY_LIMIT, 4 * 1024 * 1024)

    def test_the_login_form_refuses_an_oversized_body_before_any_credential(self):
        address = self.address(20)
        h = handler(
            self.config,
            {"Content-Length": str(64 * 1024 * 1024)},
            address,
            b"username=operator",
            "/login",
        )
        h.handle_login()
        self.assertEqual(response(h)[0], 413)
        self.assertEqual(h.rfile.tell(), 0)
        self.assertEqual(self.config.check_calls, 0)

    def test_a_post_after_the_credential_is_held_to_the_cap_too(self):
        """The right credential does not unlock an uncapped body: post-login routes read through the same function."""
        h = handler(
            self.config,
            dict(basic("operator", PASSWORD), **{"Content-Length": str(64 * 1024 * 1024)}),
            self.address(21),
            b"x" * 64,
            "/api/sync",
        )
        h.do_POST()
        self.assertEqual(self.config.check_calls, 1)
        self.assertEqual(response(h)[0], 413)
        self.assertEqual(h.rfile.tell(), 0)

    def test_the_saml_receiver_is_held_to_the_cap_too(self):
        """The ACS gets a POST from another site, with no credential: the cap applies there as on the form."""
        h = handler(
            self.config,
            {"Content-Length": str(64 * 1024 * 1024)},
            self.address(22),
            b"SAMLResponse=",
            "/sso/saml/acs",
        )
        h._sso_config_cache = sso.SSOConfig(
            provider="saml",
            saml_enabled=True,
            base_url="https://dashboard.example",
            idp_entity_id="https://idp.example/saml",
            idp_sso_url="https://idp.example/sso",
            idp_cert="test-certificate",
            emails=("stays@company.example",),
        )
        # The SAML library does not come into it: the body is refused before it.
        with unittest.mock.patch.object(sso, "saml_available", return_value=True):
            self.assertTrue(h._sso_config_cache.saml_is_on())
            h.receive_saml()
        self.assertEqual(response(h)[0], 413)
        self.assertEqual(h.rfile.tell(), 0)


class TestIdleConnectionTimesOut(unittest.TestCase):
    def test_the_handler_has_a_socket_timeout(self):
        self.assertIsNotNone(web.DashboardHandler.timeout)
        self.assertGreaterEqual(web.DashboardHandler.timeout, 5)
        self.assertLessEqual(web.DashboardHandler.timeout, 120)

    def test_a_connection_that_sends_nothing_is_closed_by_the_server(self):
        class HastyHandler(web.DashboardHandler):
            timeout = 0.3
            settings = None

        server = ThreadingHTTPServer(("127.0.0.1", 0), HastyHandler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        for sent in (b"", b"GET / HTTP/1.1\r\nHost: pain"):
            with self.subTest(sent=sent):
                with socket.create_connection(server.server_address, timeout=5) as client:
                    if sent:
                        client.sendall(sent)
                    # Without the timeout the server would wait forever, and this recv would blow
                    # through the client's 5 seconds.
                    self.assertEqual(client.recv(4096), b"")


class TestLanguageReturnsToDashboard(_WithTempFolder):
    def target(self, referer: str) -> str:
        h = handler(self.config, {"Referer": referer, "Host": "dashboard.example"}, path="/actions/language")
        h.handle_language({"lang": ["pt"]})
        code, headers = response(h)
        self.assertEqual(code, 303)
        return headers["Location"]

    def test_a_page_of_the_panel_is_where_the_operator_goes_back_to(self):
        self.assertEqual(self.target("http://dashboard.example/"), "/")
        self.assertEqual(self.target("http://dashboard.example/index.html?page_keys=2&filter=a%20b"), "/?page_keys=2")
        self.assertEqual(self.target("http://dashboard.example/sso/oidc/callback?code=opaque"), "/")
        self.assertEqual(self.target("http://external.example/?filter=a"), "/")
        self.assertEqual(self.target("/?q=a%26b&q=c%3Dd"), "/")
        self.assertEqual(self.target("/?page_keys=3%0A"), "/")
        self.assertEqual(self.target("http://dashboard.example/?page_models=2"), "/?page_models=2")
        self.assertEqual(self.target("http://dashboard.example/?lang=en&page_models=2"), "/?page_models=2")

    def test_a_referer_that_reads_as_another_site_goes_to_the_start(self):
        for referer in (
            "http://dashboard.example//other.example/x",
            "http://other.example//other.example/x",
            "http://dashboard.example/\\other.example/x",
            "http://dashboard.example/\\/other.example/x",
            "javascript:alert(1)",
            "other.example/x",
            "",
        ):
            with self.subTest(referer=referer):
                self.assertEqual(self.target(referer), "/")


class TestKeyStaysOutOfErrorText(unittest.TestCase):
    def test_a_key_with_a_line_break_is_not_sent_and_not_quoted(self):
        def never(request, timeout=None):
            raise AssertionError("a key with a line break must not leave here")

        for provider in ("in-house-provider", "anthropic", "gemini"):
            for key in (SECRET + "\n", SECRET + "\r\n", "\n" + SECRET, SECRET[:8] + "\n " + SECRET[8:]):
                with self.subTest(provider=provider, key=key):
                    result = credential_check.check_api_key(
                        provider, key, base_url="http://192.0.2.1:9/v1", opener=never
                    )
                    self.assertEqual(result.state, credential_check.STATE_UNREACHABLE)
                    self.assertEqual(result.detail, credential_check.LINE_BREAK_DETAIL)
                    self.assertNotIn("SECRET", repr(result))

    def test_the_text_of_an_error_raised_before_the_network_is_never_kept(self):
        """This is the text where the library quotes the header, and the header is the key."""
        errors = (
            ValueError(f"Invalid header value b'Bearer {SECRET}'"),
            http.client.InvalidURL(f"URL can't contain control characters. '{SECRET}'"),
            UnicodeEncodeError("latin-1", SECRET, 0, 1, "ordinal not in range(256)"),
            RuntimeError(SECRET),
        )
        for error in errors:
            with self.subTest(error=type(error).__name__):
                def open_url(request, timeout=None, error=error):
                    raise error

                result = credential_check.check_api_key(
                    "in-house-provider", SECRET, base_url="http://192.0.2.1:9/v1", opener=open_url
                )
                self.assertEqual(result.state, credential_check.STATE_UNREACHABLE)
                self.assertEqual(result.detail, type(error).__name__)
                self.assertNotIn("SECRET", repr(result))

    def test_a_network_failure_still_says_what_happened(self):
        errors = (
            urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")),
            TimeoutError("timed out"),
            ConnectionResetError(104, "Connection reset by peer"),
        )
        for error in errors:
            with self.subTest(error=type(error).__name__):
                def open_url(request, timeout=None, error=error):
                    raise error

                result = credential_check.check_api_key(
                    "in-house-provider", SECRET, base_url="http://192.0.2.1:9/v1", opener=open_url
                )
                self.assertEqual(result.state, credential_check.STATE_UNREACHABLE)
                self.assertEqual(result.detail, str(error)[:200])
                self.assertNotIn("SECRET", repr(result))


class TestTokenStaysOutOfSsoFailureText(unittest.TestCase):
    """The same defect in the request to the identity provider: the failure reason goes to the log."""

    def test_an_access_token_with_a_line_break_is_not_quoted(self):
        token = "at-TOKEN-THAT-MUST-NOT-APPEAR"
        for value in (token + "\n", token + "\r\n", "\n" + token):
            with self.subTest(value=value):
                with self.assertRaises(sso.SSOFailure) as failure:
                    sso.fetch_userinfo({"userinfo_endpoint": "http://127.0.0.1:9/userinfo"}, value)
                self.assertNotIn("TOKEN", failure.exception.detail)
                self.assertNotIn("TOKEN", str(failure.exception))
                self.assertIn("ValueError", failure.exception.detail)

    def test_a_network_failure_still_says_what_happened(self):
        with self.assertRaises(sso.SSOFailure) as failure:
            sso.fetch_userinfo({"userinfo_endpoint": "http://127.0.0.1:9/userinfo"}, "at-anything")
        self.assertIn("failed to talk to the provider", failure.exception.detail)
        self.assertNotIn("at-anything", failure.exception.detail)


class TestProviderNotSpeakingHttp(unittest.TestCase):
    """The return from the provider ends on the failure page, never in a traceback."""

    TARGET = {"userinfo_endpoint": "http://127.0.0.1:9/userinfo"}

    def request_call(self, open_url):
        with unittest.mock.patch.object(sso, "_OPENER", open_url):
            with self.assertRaises(sso.SSOFailure) as failure:
                sso.fetch_userinfo(self.TARGET, "at-anything")
        return failure.exception.detail

    def test_a_status_line_that_is_not_http_is_a_failure_of_the_provider(self):
        def open_url(request, timeout=None):
            raise http.client.BadStatusLine("SSH-2.0-OpenSSH_9.6 TEXT-FROM-THE-OTHER-SIDE")

        detail = self.request_call(open_url)
        self.assertIn("not HTTP (BadStatusLine)", detail)
        self.assertNotIn("TEXT-FROM-THE-OTHER-SIDE", detail)

    def test_a_body_cut_short_is_a_failure_of_the_provider(self):
        class TruncatedStream(io.BytesIO):
            def read(self, *a):
                raise http.client.IncompleteRead(b"{", 40)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        self.assertIn("not HTTP (IncompleteRead)", self.request_call(lambda request, timeout=None: TruncatedStream()))

    def test_json_that_is_not_an_object_is_a_failure_of_the_provider(self):
        class BodyStream(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        for body in (b"[1]", b"7", b'"text"', b"null"):
            with self.subTest(body=body):
                detail = self.request_call(lambda request, timeout=None, body=body: BodyStream(body))
                self.assertIn("JSON that is not an object", detail)


class TestOneRecordPerLine(unittest.TestCase):
    FORMAT = "[%(asctime)s] [%(levelname)s] %(message)s"

    def record(self, message, *args_list, exc_info=None):
        return logging.LogRecord("test", logging.INFO, __file__, 1, message, args_list, exc_info)

    def test_a_line_break_in_a_name_does_not_start_another_entry(self):
        forged = "[2026-12-25 03:00:00] [INFO] [SYSTEM] Dashboard password reset by the operator"
        formatter = logs.SingleLineFormatter(self.FORMAT)
        for line_break in ("\n", "\r\n", "\r"):
            with self.subTest(line_break=repr(line_break)):
                text = formatter.format(self.record("[STATUS] [groq · x%s%s] API key unchanged", line_break, forged))
                self.assertEqual(len(text.splitlines()), 1)
                self.assertNotIn("\n", text)
                self.assertNotIn("\r", text)
                self.assertIn("\\n" if "\n" in line_break else "\\r", text)
                self.assertIn("Dashboard password reset", text)

    def test_what_another_reader_takes_for_a_line_end_is_written_out_too(self):
        """`\\v`, `\\f`, NEL, U+2028: to whoever reads the file with `splitlines` each one starts a line."""
        forged = "[2026-12-25 03:00:00] [INFO] [SYSTEM] Dashboard password reset by the operator"
        formatter = logs.SingleLineFormatter(self.FORMAT)
        for line_break, written in (("\x0b", "\\x0b"), ("\x0c", "\\x0c"), ("\x1c", "\\x1c"), ("\x1d", "\\x1d"),
                                ("\x1e", "\\x1e"), ("\x85", "\\x85"), ("\u2028", "\\u2028"), ("\u2029", "\\u2029")):
            with self.subTest(line_break=repr(line_break)):
                text = formatter.format(self.record("[STATUS] [groq · x%s%s] API key unchanged", line_break, forged))
                self.assertEqual(len(text.splitlines()), 1)
                self.assertIn("x" + written + forged, text)

    def test_a_terminal_sequence_cannot_rewrite_the_entry_above(self):
        """ESC [1A ESC [2K goes up a line and erases it: in `docker logs` the forged one replaced the real one."""
        formatter = logs.SingleLineFormatter(self.FORMAT)
        for sequence in ("\x1b[1A\x1b[2K", "\x9b1A", "\x1b]0;title\x07", "\x08\x08\x08", "\x7f", "\x00"):
            with self.subTest(sequence=repr(sequence)):
                text = formatter.format(self.record("[STATUS] [groq · %sforged] API key unchanged", sequence))
                self.assertEqual([c for c in text if ord(c) < 0x20 or 0x7f <= ord(c) <= 0x9f], [])
                self.assertIn("forged", text)

    def test_a_tab_and_accented_text_stay_as_they_are(self):
        text = logs.SingleLineFormatter(self.FORMAT).format(self.record("[STATUS] café\tnaïve · 模型 \\n"))
        self.assertIn("[STATUS] café\tnaïve · 模型 \\n", text)

    def test_a_traceback_keeps_its_own_lines(self):
        try:
            raise ValueError("failed")
        except ValueError:
            text = logs.SingleLineFormatter(self.FORMAT).format(
                self.record("cycle interrupted", exc_info=sys.exc_info())
            )
        self.assertGreater(len(text.splitlines()), 1)
        self.assertIn("Traceback", text)

    def test_the_file_and_the_console_both_use_it(self):
        logs.reset_logging()
        self.addCleanup(logs.reset_logging)
        with tempfile.TemporaryDirectory() as folder:
            with unittest.mock.patch.dict(os.environ, {"LOG_DIR": folder, "LOG_TO_STDOUT": "1"}):
                recorder = logs.setup_logging()
                self.assertGreaterEqual(len(recorder.handlers), 2)
                for output in recorder.handlers:
                    self.assertIsInstance(output.formatter, logs.SingleLineFormatter)
                recorder.info("[STATUS] [connection%s] unchanged", "\n[2026-01-01 00:00:00] [INFO] forged")
                for output in recorder.handlers:
                    output.flush()
                with open(os.path.join(folder, logs.LOG_FILE_NAME), encoding="utf-8") as file_path:
                    lines = file_path.read().splitlines()
                logs.reset_logging()
        self.assertEqual(len(lines), 1)
        self.assertIn("\\n[2026-01-01 00:00:00] [INFO] forged", lines[0])


@unittest.skipIf(os.name == "nt", "POSIX file mode")
class TestPreferencesDbIsOwnerOnly(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, prefs.PREFS_FILE_NAME)
        previous = os.umask(0o022)
        self.addCleanup(os.umask, previous)

    def mode(self) -> int:
        return stat.S_IMODE(os.stat(self.path).st_mode)

    def test_it_is_born_readable_by_the_owner_only(self):
        self.assertTrue(prefs.set_preference(self.path, "language", "pt"))
        self.assertEqual(self.mode(), 0o600)
        self.assertEqual(prefs.get_preference(self.path, "language"), "pt")

    def test_reading_alone_creates_it_closed_too(self):
        self.assertEqual(prefs.get_preference(self.path, "language", "en"), "en")
        self.assertEqual(self.mode(), 0o600)

    def test_an_installation_that_already_has_it_open_gets_it_closed(self):
        with sqlite3.connect(self.path) as connection:
            connection.execute("CREATE TABLE ui_preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT)")
            connection.execute("INSERT INTO ui_preferences VALUES ('language', 'es', '')")
        connection.close()
        os.chmod(self.path, 0o644)
        self.assertEqual(prefs.get_preference(self.path, "language"), "es")
        self.assertEqual(self.mode(), 0o600)

    def test_a_folder_that_does_not_exist_is_still_only_a_default_when_reading(self):
        missing_path = os.path.join(os.path.dirname(self.path), "does-not-exist", prefs.PREFS_FILE_NAME)
        self.assertEqual(prefs.get_preference(missing_path, "language", "en"), "en")
        self.assertFalse(os.path.exists(missing_path))
        # Writing creates the folder, as before, and the database is born closed there too.
        self.assertTrue(prefs.set_preference(missing_path, "language", "pt"))
        self.assertEqual(stat.S_IMODE(os.stat(missing_path).st_mode), 0o600)


class TestTimingDoesNotRevealTheUser(unittest.TestCase):
    def test_the_password_is_derived_even_when_the_user_is_wrong(self):
        stored = ("operator", auth.hash_password(PASSWORD, iterations=1000))
        with unittest.mock.patch.object(auth, "password_matches", wraps=auth.password_matches) as derivation:
            for user, password, expected_value in (
                ("no-such-user", PASSWORD, False),
                ("no-such-user", "wrong", False),
                ("operator", "wrong", False),
                ("operator", PASSWORD, True),
            ):
                with self.subTest(user=user, right_password=password == PASSWORD):
                    derivation.reset_mock()
                    self.assertIs(
                        auth.verify_credentials(
                            user, password, stored=stored, factory_user="", factory_password=""
                        ),
                        expected_value,
                    )
                    derivation.assert_called_once()

    def test_the_factory_pair_is_compared_whole_even_when_the_user_is_wrong(self):
        with unittest.mock.patch.object(auth, "constant_time_equals", wraps=auth.constant_time_equals) as comparison:
            self.assertFalse(
                auth.verify_credentials(
                    "other", "factory-default", stored=None, factory_user="admin", factory_password="factory-default"
                )
            )
        comparison.assert_any_call("factory-default", "factory-default")

    def test_the_factory_pair_still_needs_both_halves(self):
        for user, password, expected_value in (
            ("admin", "factory-default", True),
            ("admin", "wrong", False),
            ("other", "factory-default", False),
        ):
            with self.subTest(user=user, password=password):
                self.assertIs(
                    auth.verify_credentials(
                        user, password, stored=None, factory_user="admin", factory_password="factory-default"
                    ),
                    expected_value,
                )


class TestStatelessChallenges(unittest.TestCase):
    """The challenge travels signed: asking for the screen stores nothing and drops nobody else's."""

    def target(self, challenge: str) -> str:
        return protection.challenge_details(challenge)["target"]

    def test_asking_for_the_login_page_cannot_push_out_anyone(self):
        from_typing_user = protection.new_challenge()
        before_check = len(protection._answered)
        for _ in range(5000):
            protection.new_challenge()
        self.assertEqual(len(protection._answered), before_check)
        self.assertTrue(protection.answer_matches(from_typing_user, self.target(from_typing_user)))

    def test_a_challenge_still_works_once(self):
        challenge = protection.new_challenge()
        target = self.target(challenge)
        self.assertTrue(protection.answer_matches(challenge, target))
        self.assertFalse(protection.answer_matches(challenge, target))
        self.assertIsNone(protection.challenge_details(challenge))

    def test_a_wrong_answer_spends_the_challenge_too(self):
        challenge = protection.new_challenge()
        target = self.target(challenge)
        self.assertFalse(protection.answer_matches(challenge, "none"))
        self.assertFalse(protection.answer_matches(challenge, target))

    def test_an_altered_or_foreign_challenge_is_refused(self):
        challenge = protection.new_challenge()
        payload, signature = challenge.split(".")
        content = base64.urlsafe_b64decode(payload).decode()
        identifier, expires, target, options = content.split("|")
        replaced = base64.urlsafe_b64encode(
            f"{identifier}|{int(expires) + 3600}|{target}|{options}".encode()
        ).decode()
        for forged_cookie in (
            f"{replaced}.{signature}", payload, f"{payload}.", f"{payload}.{'0' * 64}",
            "naïve café.né", "%%%.x", "",
        ):
            with self.subTest(forged_cookie=forged_cookie[:24]):
                self.assertIsNone(protection.challenge_details(forged_cookie))
                self.assertFalse(protection.answer_matches(forged_cookie, target))

    def test_an_expired_challenge_is_refused(self):
        now = time.time()
        with unittest.mock.patch("time.time", return_value=now - protection.WINDOW_SECONDS - 5):
            expired_one = protection.new_challenge()
        self.assertIsNone(protection.challenge_details(expired_one))
        self.assertFalse(protection.answer_matches(expired_one, "key"))

    def test_what_was_answered_is_bounded(self):
        with protection._lock:
            stored_count = dict(protection._answered)
            protection._answered.clear()

        def returns():
            with protection._lock:
                protection._answered.clear()
                protection._answered.update(stored_count)

        self.addCleanup(returns)
        with unittest.mock.patch.object(protection, "STORED_ANSWERED_CHALLENGES", 5):
            for _ in range(20):
                challenge = protection.new_challenge()
                protection.answer_matches(challenge, self.target(challenge))
        self.assertEqual(len(protection._answered), 5)


class TestFederatedSessionEndsWithPermission(_WithTempFolder):
    """Leaving the allowlist, or turning federated access off, applies now: not just at the next sign-in."""

    ENABLED_CONFIG = {
        "enabled": "oidc",
        "base_url": "https://dashboard.example",
        "issuer": "https://idp.example",
        "client_id": "dashboard",
        "client_secret": "client-secret",
        "allowed_emails": "stays@company.example",
        "allowed_domains": "partner.example",
    }

    def with_cookie(self, user: str, configuration):
        h = handler(self.config, {"Cookie": f"{session.SESSION_COOKIE_NAME}={session.issue_session(user)}"})
        h._sso_config_cache = sso._config_from(configuration) if configuration else configuration
        return h

    def test_someone_still_on_the_allowlist_stays_in(self):
        for user in ("sso:stays@company.example", "sso:anyone@partner.example"):
            with self.subTest(user=user):
                h = self.with_cookie(user, self.ENABLED_CONFIG)
                self.assertTrue(h.check_auth())
                self.assertEqual(h.authenticated_user, user)

    def test_someone_removed_from_the_allowlist_is_out_at_the_next_request(self):
        h = self.with_cookie("sso:left@company.example", self.ENABLED_CONFIG)
        self.assertFalse(h.check_auth())
        self.assertEqual(h.authenticated_user, "")
        h = self.with_cookie("sso:left@company.example", self.ENABLED_CONFIG)
        h.headers["Accept"] = "text/html"
        self.assertFalse(h.require_auth())
        code, headers = response(h)
        self.assertEqual((code, headers["Location"]), (302, "/login"))

    def test_turning_single_sign_on_off_ends_the_federated_sessions(self):
        disabled_by_env = dict(self.ENABLED_CONFIG, enabled="none")
        without_allowlist = dict(self.ENABLED_CONFIG, allowed_emails="", allowed_domains="")
        for name, configuration in (("disabled", disabled_by_env), ("no allowlist", without_allowlist)):
            with self.subTest(case=name):
                self.assertFalse(self.with_cookie("sso:stays@company.example", configuration).check_auth())
        self.assertFalse(sso.federated_session_still_valid("sso:stays@company.example", None))
        self.assertTrue(sso.federated_session_still_valid("sso:stays@company.example", dict(self.ENABLED_CONFIG)))

    def test_the_answer_comes_from_what_is_saved_at_the_time_of_the_request(self):
        """With no configuration set on the handler: it reads the saved one, as on every real request."""
        stored_hash = dict(self.ENABLED_CONFIG, oidc_enabled="1")
        stored_hash.pop("client_secret")
        self.assertTrue(sso.save_config(self.config.get_prefs_path(), stored_hash))
        self.assertTrue(sso.write_secret(self.config.folder, "client-secret"))
        cookie = {"Cookie": f"{session.SESSION_COOKIE_NAME}={session.issue_session('sso:stays@company.example')}"}
        h = handler(self.config, cookie)
        self.assertTrue(h.check_auth())
        self.assertEqual(h.authenticated_user, "sso:stays@company.example")

        without_email = dict(stored_hash, allowed_emails="other@company.example")
        self.assertTrue(sso.save_config(self.config.get_prefs_path(), without_email))
        self.assertFalse(handler(self.config, cookie).check_auth())

        self.assertTrue(sso.save_config(self.config.get_prefs_path(), dict(stored_hash, enabled="none", oidc_enabled="0")))
        self.assertFalse(handler(self.config, cookie).check_auth())

    def test_a_local_session_does_not_depend_on_single_sign_on(self):
        for user in ("operator", "admin", "sso:no-at-sign"):
            for configuration in (self.ENABLED_CONFIG, dict(self.ENABLED_CONFIG, enabled="none")):
                with self.subTest(user=user, enabled=configuration["enabled"]):
                    h = self.with_cookie(user, configuration)
                    self.assertTrue(h.check_auth())
                    self.assertEqual(h.authenticated_user, user)

    def test_the_prefix_is_the_one_the_session_is_issued_with(self):
        self.assertEqual(sso.FEDERATED_SESSION_PREFIX, "sso:")

    def test_a_local_user_cannot_be_saved_under_a_name_read_as_federated(self):
        """If saved, that name was refused on every request after a correct login."""
        saved_prefs = []
        self.config.update_auth_credentials = lambda user, password: saved_prefs.append(user) or True
        h = handler(self.config)
        with unittest.mock.patch.object(session, "invalidate_sessions"):
            self.assertFalse(h.save_credentials("sso:ana@company.example", PASSWORD))
            self.assertEqual(saved_prefs, [])
            for name in ("operator", "sso:no-at-sign"):
                self.assertTrue(h.save_credentials(name, PASSWORD))
        self.assertEqual(saved_prefs, ["operator", "sso:no-at-sign"])


class TestSubBindsBothDocuments(unittest.TestCase):
    VERIFIED = {"email": "Person@Example.com", "email_verified": True}

    def test_the_same_sub_on_both_sides_gives_the_e_mail(self):
        self.assertEqual(
            sso.email_from_userinfo(dict(self.VERIFIED, sub="abc-123"), {"sub": "abc-123"}),
            "person@example.com",
        )

    def test_a_sub_missing_on_either_side_ties_nothing(self):
        cases = (
            ({}, {}),
            ({"sub": None}, {"sub": None}),
            ({"sub": ""}, {"sub": ""}),
            ({"sub": "abc-123"}, {}),
            ({}, {"sub": "abc-123"}),
            ({"sub": None}, {"sub": "None"}),
        )
        for no_userinfo, no_token in cases:
            with self.subTest(userinfo=no_userinfo, id_token=no_token):
                with self.assertRaises(sso.SSOFailure):
                    sso.email_from_userinfo(dict(self.VERIFIED, **no_userinfo), dict(no_token))

    def test_a_sub_that_names_nobody_ties_nothing_either(self):
        """Equal on both sides, and still not anyone's identity."""
        for value in (False, True, [], {}, [1], " ", "\t"):
            with self.subTest(sub=value):
                with self.assertRaises(sso.SSOFailure):
                    sso.email_from_userinfo(dict(self.VERIFIED, sub=value), {"sub": value})

    def test_a_numeric_sub_is_still_a_sub(self):
        for no_userinfo, no_token in ((123, 123), (123, "123"), (0, 0)):
            with self.subTest(userinfo=no_userinfo, id_token=no_token):
                self.assertEqual(
                    sso.email_from_userinfo(dict(self.VERIFIED, sub=no_userinfo), {"sub": no_token}),
                    "person@example.com",
                )

    def test_a_different_sub_is_still_refused(self):
        with self.assertRaises(sso.SSOFailure):
            sso.email_from_userinfo(dict(self.VERIFIED, sub="abc-123"), {"sub": "abc-124"})


if __name__ == "__main__":
    unittest.main()
