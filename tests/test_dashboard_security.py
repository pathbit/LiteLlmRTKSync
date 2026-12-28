"""Who can do what on the dashboard, measured over HTTP on a real server.

Current password to change the password, request origin, session ended on "Sign
out", Basic door with local login disabled, visitor address behind a proxy, names
the dashboard answers to, connection cap, request timeout and what the pages let
the browser run.
"""

import base64
import hashlib
import http.client
import importlib
import json
import logging
import os
import re
import select
import socket
import stat
import tempfile
import threading
import time
import unittest.mock
from html.parser import HTMLParser
from urllib.parse import urlencode, urlsplit

from litellm_rtksync import config, logs, prefs, protection, session, sso, web

PASSWORD = "Right-Password-9!"
NEW_PASSWORD = "Other-Password-7#"
# LiteLlmRTKSync starts differently and has no JSON route for changing the password.
OWN_STARTUP = hasattr(web, "start_web")
HAS_JSON_ROUTE = hasattr(web.DashboardHandler, "handle_change_password")


def module(name: str):
    """A module of the same package, fetched only in the test that uses it."""
    return importlib.import_module(f"{web.__package__}.{name}")


def basic(user: str, password: str) -> dict:
    pair = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {pair}"}


class _Dashboard(unittest.TestCase):
    """A real dashboard, on an ephemeral port, with a local account and a recovery credential."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        env = unittest.mock.patch.dict(os.environ, {"DATA_DIR": self.folder, "OIDC_CLIENT_SECRET": "secret"})
        env.start()
        self.addCleanup(env.stop)
        for name in ("SSO_DISABLED", "TRUSTED_PROXIES", "ALLOWED_HOSTS"):
            os.environ.pop(name, None)
        # The growing delay belongs to another test; here it would only slow things down.
        no_delay = unittest.mock.patch.object(protection, "INITIAL_DELAY_SECONDS", 0)
        no_delay.start()
        self.addCleanup(no_delay.stop)
        self.forget_attempts()
        self.addCleanup(self.forget_attempts)
        self.server = None
        self.addCleanup(self.stop_server)
        self.start_server()

    def forget_attempts(self):
        with protection._lock:
            protection._attempts.clear()
            protection._failures.clear()

    def start_server(self, **extras):
        self.stop_server()
        if OWN_STARTUP:
            self.settings = config.Settings(
                data_dir=self.folder, web_host="127.0.0.1", web_port=0, validate_credentials=False,
                cron_enabled=False, **extras
            )
        else:
            self.settings = config.Settings(
                db_path=os.path.join(self.folder, "data.sqlite"), web_host="127.0.0.1", web_port=0, **extras
            )
        self.assertTrue(self.settings.update_auth_credentials("operator", PASSWORD))
        self.recovery = self.settings.ensure_recovery_hash()[0]
        if OWN_STARTUP:
            self.server = web.start_web(self.settings, None)
        else:
            self.server = web.start_web_server("127.0.0.1", 0, self.settings.db_path, settings=self.settings)
        self.port = self.server.server_port

    def stop_server(self):
        if self.server is None:
            return
        scheduler = getattr(self.server, "cron_scheduler", None)
        if scheduler is not None:
            scheduler.stop()
        self.server.shutdown()
        self.server.server_close()
        self.server = None
        web.DashboardHandler.settings = None

    def enable_sso(self, local_password: bool = True):
        self.assertTrue(sso.save(self.settings.get_prefs_path(), {
            sso.KEY_PROVIDER: "oidc",
            sso.KEY_OIDC_ENABLED: "1",
            sso.KEY_PASSWORD_ENABLED: "1" if local_password else "0",
            sso.KEY_BASE_URL: "https://dashboard.public.example",
            sso.KEY_OIDC_ISSUER: "https://idp.example",
            sso.KEY_OIDC_CLIENT_ID: "dashboard",
            sso.KEY_ALLOWED_EMAILS: "stays@company.example",
        }))

    def request_page(self, method, route, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            connection.request(method, route, body=body, headers=headers or {})
            response = connection.getresponse()
            return response.status, response.headers, response.read().decode("utf-8", "replace")
        finally:
            connection.close()

    def browser(self, cookie: str = "") -> dict:
        """What a browser sends in a form from the page itself."""
        headers = {
            "Origin": f"http://127.0.0.1:{self.port}",
            "Content-Type": "application/x-www-form-urlencoded",
        }
        if cookie:
            headers["Cookie"] = cookie
        return headers

    def sign_in(self, user: str, password: str, **extras):
        """(status, cookie) of the sign-in form."""
        status, headers, _ = self.request_page(
            "POST", "/login", urlencode({"username": user, "password": password}), dict(self.browser(), **extras)
        )
        return status, (headers.get("Set-Cookie") or "").split(";")[0]

    def session(self, user: str = "operator", password: str = PASSWORD) -> str:
        status, cookie = self.sign_in(user, password)
        self.assertEqual(status, 302)
        return cookie

    def swap(self, headers: dict, current_password=None):
        fields = {"user": "operator", "password": NEW_PASSWORD}
        if current_password is not None:
            fields["current_password"] = current_password
        status, response, _ = self.request_page("POST", "/actions/credentials", urlencode(fields), headers)
        return status, response.get("Location", "")

    def password_in_force(self) -> str:
        for password in (PASSWORD, NEW_PASSWORD):
            if self.settings.verify_credentials("operator", password):
                return password
        return ""


class TestCurrentPassword(_Dashboard):
    def test_a_local_session_only_changes_it_with_the_current_password(self):
        cookie = self.session()
        for current_password in (None, "", "Wrong-Password-1!"):
            with self.subTest(current_password=current_password):
                status, target = self.swap(self.browser(cookie), current_password)
                self.assertEqual(status, 303)
                self.assertIn("tone=danger", target)
                self.assertEqual(self.password_in_force(), PASSWORD)
        self.assertEqual(self.swap(self.browser(cookie), PASSWORD), (303, "/credentials-updated"))
        self.assertEqual(self.password_in_force(), NEW_PASSWORD)

    def test_a_recovery_session_only_asks_for_the_new_password(self):
        cookie = self.session("admin", self.recovery)
        self.assertEqual(self.swap(self.browser(cookie)), (303, "/credentials-updated"))
        self.assertEqual(self.password_in_force(), NEW_PASSWORD)

    def test_a_federated_session_uses_the_local_dashboard_password(self):
        self.enable_sso()
        headers = self.browser(f"{session.SESSION_COOKIE_NAME}={session.issue_session('sso:stays@company.example')}")
        self.swap(headers)
        self.assertEqual(self.password_in_force(), PASSWORD)
        self.assertEqual(self.swap(headers, PASSWORD), (303, "/credentials-updated"))
        self.assertEqual(self.password_in_force(), NEW_PASSWORD)

    def test_a_cookie_cannot_declare_itself_recovery(self):
        name, _, value = self.session().partition("=")
        encoded, signature = value.rsplit(".", 1)
        payload = base64.urlsafe_b64decode(encoded).decode()
        forged = payload.replace("|-|", "|r|")
        self.assertNotEqual(forged, payload)
        forged_cookie = base64.urlsafe_b64encode(forged.encode()).decode()
        status, target = self.swap(self.browser(f"{name}={forged_cookie}.{signature}"))
        self.assertEqual(status, 401)
        self.assertEqual(self.password_in_force(), PASSWORD)

    def test_the_field_only_shows_to_whoever_needs_it(self):
        for user, password, appears in (("operator", PASSWORD, True), ("admin", self.recovery, False)):
            with self.subTest(user=user):
                status, _, page = self.request_page("GET", "/", headers={"Cookie": self.session(user, password)})
                self.assertEqual(status, 200)
                self.assertIn('name="password"', page)
                # `id`, not `name`: the SSO form has a field with the same name.
                self.assertEqual('id="currentPassword"' in page, appears)

    def test_a_wrong_current_password_spends_the_cap(self):
        cookie = self.session()
        for _ in range(protection.ATTEMPTS_PER_WINDOW):
            self.swap(self.browser(cookie), "Wrong-Password-1!")
        status, _ = self.swap(self.browser(cookie), PASSWORD)
        self.assertEqual(status, 429)
        self.assertEqual(self.password_in_force(), PASSWORD)

    @unittest.skipUnless(HAS_JSON_ROUTE, "this dashboard has no /api/change-password")
    def test_the_json_route_asks_for_the_current_password(self):
        headers = dict(self.browser(self.session()), **{"Content-Type": "application/json"})
        for current, expected_value in ((None, 403), ("Wrong-Password-1!", 403), (PASSWORD, 200)):
            with self.subTest(current=current):
                body = {"newUser": "operator", "newPassword": NEW_PASSWORD}
                if current:
                    body["currentPassword"] = current
                status, _, text = self.request_page("POST", "/api/change-password", json.dumps(body), headers)
                self.assertEqual(status, expected_value, text)
                self.assertEqual(json.loads(text)["success"], expected_value == 200)
        self.assertEqual(self.password_in_force(), NEW_PASSWORD)

    def test_a_json_body_that_is_not_an_object_still_gets_an_answer(self):
        headers = dict(self.browser(self.session()), **{"Content-Type": "application/json"})
        routes = ["/api/sso/test-oidc", "/api/sso/test-saml"]
        routes += ["/api/change-password"] if HAS_JSON_ROUTE else []
        for route in routes:
            for body in ("[1]", "null"):
                with self.subTest(route=route, body=body):
                    status, _, text = self.request_page("POST", route, body, headers)
                    self.assertIn(status, (200, 500))
                    self.assertIsInstance(json.loads(text), dict)
        self.assertEqual(self.password_in_force(), PASSWORD)

    def test_over_basic_the_request_credential_is_already_the_proof(self):
        headers = dict(basic("operator", PASSWORD), **{"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(self.swap(headers), (303, "/credentials-updated"))


class TestRequestOrigin(_Dashboard):
    def test_a_null_or_missing_origin_does_not_pass_with_a_cookie(self):
        cookie = self.session()
        form = {"Cookie": cookie, "Content-Type": "application/x-www-form-urlencoded"}
        for extra in ({"Origin": "null"}, {}):
            with self.subTest(extra=extra):
                status, target = self.swap(dict(form, **extra), PASSWORD)
                self.assertEqual(status, 303)
                self.assertIn("tone=danger", target)
                self.assertEqual(self.password_in_force(), PASSWORD)

    def test_the_page_itself_sends_the_origin(self):
        _, headers, _ = self.request_page("GET", "/login")
        self.assertEqual(headers["Referrer-Policy"], "same-origin")

    def test_a_login_from_another_site_is_refused_without_spending_the_cap(self):
        for extra in ({"Origin": "https://other.example"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}):
            headers = dict({"Content-Type": "application/x-www-form-urlencoded"}, **extra)
            for _ in range(protection.ATTEMPTS_PER_WINDOW + 1):
                status = self.request_page("POST", "/login", "username=x&password=y", headers)[0]
                self.assertEqual(status, 403, extra)
        self.assertEqual(self.sign_in("operator", PASSWORD)[0], 302)


class TestSignOut(_Dashboard):
    def test_an_old_cookie_does_not_get_back_in(self):
        first_page, second_page = self.session(), self.session()
        self.assertEqual(self.request_page("POST", "/logout", "", self.browser(first_page))[0], 302)
        self.assertEqual(self.request_page("GET", "/api/status", headers={"Cookie": first_page})[0], 401)
        self.assertEqual(self.request_page("GET", "/api/status", headers={"Cookie": second_page})[0], 200)

    def test_an_invalid_cookie_takes_no_slot_in_the_list(self):
        before_check = len(session._closed_sessions)
        for value in ("x.y", session.issue_session("operator", now=0)):
            self.request_page("POST", "/logout", "", {"Cookie": f"{session.SESSION_COOKIE_NAME}={value}"})
        self.assertEqual(len(session._closed_sessions), before_check)


class TestBasicDoorWithLocalLoginDisabled(_Dashboard):
    def status(self, user, password) -> int:
        return self.request_page("GET", "/api/status", headers=basic(user, password))[0]

    def test_only_recovery_gets_in(self):
        self.assertEqual(self.status("operator", PASSWORD), 200)
        self.enable_sso(local_password=False)
        self.assertEqual(self.status("operator", PASSWORD), 401)
        self.assertEqual(self.status("admin", self.recovery), 200)


class TestTwoDoorsAndChallenge(_Dashboard):
    def basic_status(self, password: str) -> int:
        return self.request_page("GET", "/api/status", headers=basic("operator", password))[0]

    def test_a_script_with_the_old_password_does_not_lock_the_form(self):
        for _ in range(protection.ATTEMPTS_PER_WINDOW + 1):
            self.basic_status("Wrong-Password-1!")
        self.assertEqual(self.basic_status(PASSWORD), 429)
        self.assertEqual(self.sign_in("operator", PASSWORD)[0], 302)

    def test_a_locked_form_does_not_break_monitoring(self):
        for _ in range(protection.ATTEMPTS_PER_WINDOW + 1):
            self.sign_in("operator", "Wrong-Password-1!")
        self.assertEqual(self.sign_in("operator", PASSWORD)[0], 429)
        self.assertEqual(self.basic_status(PASSWORD), 200)

    def test_opening_the_screen_many_times_drops_nobodys_challenge(self):
        for _ in range(protection.FAILURES_BEFORE_CHALLENGE):
            self.sign_in("operator", "Wrong-Password-1!")
        challenge = re.search(r'name="challenge" value="([^"]+)"', self.request_page("GET", "/login")[2]).group(1)
        for _ in range(60):
            self.request_page("GET", "/login")
        details = protection.challenge_details(challenge)
        self.assertIsNotNone(details)
        fields = {"username": "operator", "password": PASSWORD, "challenge": challenge, "answer": details["target"]}
        self.assertEqual(self.request_page("POST", "/login", urlencode(fields), self.browser())[0], 302)


class TestBehindAProxy(_Dashboard):
    def lock_out(self, visitor: str) -> None:
        for _ in range(protection.ATTEMPTS_PER_WINDOW + 1):
            self.sign_in("operator", "Wrong-Password-1!", **{"X-Forwarded-For": visitor})

    def test_without_a_listed_proxy_the_header_does_not_count(self):
        self.lock_out("203.0.113.1")
        self.assertEqual(self.sign_in("operator", PASSWORD, **{"X-Forwarded-For": "203.0.113.2"})[0], 429)

    def test_with_the_proxy_listed_each_visitor_has_its_own_window(self):
        self.start_server(trusted_proxies=module("boundary").parse_trusted_proxies("127.0.0.1"))
        self.lock_out("203.0.113.1")
        self.assertEqual(self.sign_in("operator", PASSWORD, **{"X-Forwarded-For": "203.0.113.2"})[0], 302)
        # What the visitor writes on the left does not change who they are.
        forged_cookie = {"X-Forwarded-For": "203.0.113.9, 203.0.113.1"}
        self.assertEqual(self.sign_in("operator", PASSWORD, **forged_cookie)[0], 429)

    def test_the_address_that_counts(self):
        boundary = module("boundary")
        proxies = boundary.parse_trusted_proxies("10.0.0.0/8, 127.0.0.1")
        for peer, forwarded, expected_value in (
            ("198.51.100.7", ["203.0.113.1"], "198.51.100.7"),  # unlisted peer
            ("127.0.0.1", ["203.0.113.1"], "203.0.113.1"),
            ("10.1.2.3", ["6.6.6.6, 203.0.113.1, 10.9.9.9"], "203.0.113.1"),
            ("10.1.2.3", ["203.0.113.1", "10.9.9.9"], "203.0.113.1"),
            ("::ffff:127.0.0.1", ["203.0.113.1"], "203.0.113.1"),
            ("127.0.0.1", ["203.0.113.1, junk"], "127.0.0.1"),
            ("127.0.0.1", ["203.0.113.1:4000"], "127.0.0.1"),
            ("127.0.0.1", ["10.0.0.1"], "127.0.0.1"),
            ("127.0.0.1", None, "127.0.0.1"),
        ):
            with self.subTest(peer=peer, forwarded=forwarded):
                self.assertEqual(boundary.client_ip(peer, forwarded, proxies), expected_value)

    def test_trusted_proxies_come_from_the_environment_and_refuse_garbage(self):
        with unittest.mock.patch.dict(os.environ, {"TRUSTED_PROXIES": "172.18.0.0/16", "ALLOWED_HOSTS": "A.example, b:9090"}):
            read_value = config.Settings.from_env()
        self.assertEqual([str(network) for network in read_value.trusted_proxies], ["172.18.0.0/16"])
        self.assertEqual(read_value.allowed_hosts, ("a.example", "b"))
        with unittest.mock.patch.dict(os.environ, {"TRUSTED_PROXIES": "my-proxy"}):
            with self.assertRaisesRegex(ValueError, "TRUSTED_PROXIES"):
                config.Settings.from_env()


class TestServedHostNames(_Dashboard):
    def status(self, host: str, route: str = "/login") -> int:
        return self.request_page("GET", route, headers={"Host": host})[0]

    def test_an_unknown_host_name_gets_421(self):
        for host in ("127.0.0.1:9", "[::1]:9090", "192.168.1.20:9091", "localhost:9090",
                     "dashboard-sync:9090", "dashboard.localhost"):
            with self.subTest(host=host):
                self.assertEqual(self.status(host), 200)
        for host in ("rebind.attacker.example:9090", "attacker.example", "[:"):
            with self.subTest(host=host):
                self.assertEqual(self.status(host), 421)
        # The health probe gives nothing away, and its caller does not always pick the name.
        self.assertNotEqual(self.status("attacker.example", "/healthz"), 421)

    def test_the_refusal_page_declares_the_language_it_is_written_in(self):
        status, _, page = self.request_page(
            "GET", "/login", headers={"Host": "attacker.example", "Cookie": "rtksync_lang=es"})
        self.assertEqual(status, 421)
        self.assertIn('<html lang="es"', page)

    def test_the_public_sso_host_and_the_listed_ones_are_served(self):
        self.assertEqual(self.status("dashboard.public.example"), 421)
        self.enable_sso()
        self.assertEqual(self.status("dashboard.public.example"), 200)
        self.start_server(allowed_hosts=module("boundary").parse_allowed_hosts("dashboard.company.example"))
        self.assertEqual(self.status("Dashboard.Company.example:8443"), 200)

    def test_not_even_basic_auth_acts_for_an_unknown_host(self):
        headers = dict(basic("operator", PASSWORD), **{
            "Host": "rebind.attacker.example",
            "Origin": "http://rebind.attacker.example",
            "Content-Type": "application/x-www-form-urlencoded",
        })
        self.assertEqual(self.swap(headers)[0], 421)
        self.assertEqual(self.password_in_force(), PASSWORD)


class TestConnectionsAndDeadline(_Dashboard):
    def test_over_the_cap_a_connection_gets_503(self):
        class Small(web.QuietThreadingHTTPServer):
            limit = 2

        server = Small(("127.0.0.1", 0), web.DashboardHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_port
        idle_connections = [socket.create_connection(("127.0.0.1", self.port), timeout=5) for _ in range(2)]
        try:
            time.sleep(0.3)
            # The refusal arrives with no request at all: it is written as soon as the
            # connection is accepted.
            with socket.create_connection(("127.0.0.1", self.port), timeout=5) as excess:
                self.assertIn(b" 503 ", excess.recv(200))
        finally:
            for idle_one in idle_connections:
                idle_one.close()
        time.sleep(0.3)
        self.assertEqual(self.request_page("GET", "/robots.txt")[0], 200)

    def drip_feed(self, started_at: bytes, seconds: float = 6.0) -> bool:
        """Sends one byte every 0.2 s. True if the server gave up before the time was out."""
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as connection:
            connection.sendall(started_at)
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                try:
                    connection.sendall(b"a")
                    if select.select([connection], [], [], 0.2)[0] and not connection.recv(4096):
                        return True
                except OSError:
                    return True
        return False

    def test_the_whole_request_has_a_deadline(self):
        with unittest.mock.patch.object(web.DashboardHandler, "REQUEST_DEADLINE", 1.0, create=True):
            self.assertTrue(self.drip_feed(b"GET /robots.txt HTTP/1.1\r\nX-Drip: "))
            self.assertTrue(self.drip_feed(
                b"POST /login HTTP/1.1\r\nHost: localhost\r\nContent-Length: 4000\r\n\r\n"
            ))
            self.assertEqual(self.request_page("GET", "/robots.txt")[0], 200)


class _PageScripts(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.scripts = []
        self.cdn_links = []
        self.handlers = []
        self.current = None
        self.feed(page)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.handlers.extend(name for name, _ in attrs if re.fullmatch(r"on[a-z]+", name))
        # The first occurrence of an HTML attribute wins.
        attributes = dict(reversed(attrs))
        if tag == "script":
            self.current = attributes
            self.body = []
        elif tag == "link" and urlsplit(attributes.get("href") or "").hostname == "cdn.jsdelivr.net":
            self.cdn_links.append(attributes)

    def handle_data(self, data):
        if self.current is not None:
            self.body.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.current is not None:
            self.scripts.append((self.current, "".join(self.body)))
            self.current = None


class TestPageScripts(unittest.TestCase):
    def test_cdn_links_use_the_exact_host(self):
        page = _PageScripts(
            '<link href="https://CDN.JSDELIVR.NET/asset.css">'
            '<link href="https://cdn.jsdelivr.net.example.org/extra.css">'
            '<link href="/other?file=cdn.jsdelivr.net">'
        )
        self.assertEqual(page.cdn_links, [{"href": "https://CDN.JSDELIVR.NET/asset.css"}])

    def test_mixed_case_tags_and_attributes_keep_the_exact_inline_text(self):
        page = _PageScripts(
            '<ScRiPt>if (a < b && c > d) f("&amp;");</SCRIPT>'
            "<SCRIPT SRC='/asset.js' onLoad = 'run()'></sCrIpT>"
            "<button ONCLICK='go()'>Run</button>"
        )
        self.assertEqual(page.scripts, [({}, 'if (a < b && c > d) f("&amp;");'),
                                        ({"src": "/asset.js", "onload": "run()"}, "")])
        self.assertEqual(page.handlers, ["onload", "onclick"])


class TestWhatThePageRuns(_Dashboard):
    def pages(self):
        cookie = self.session()
        yield self.request_page("GET", "/login")
        yield self.request_page("GET", "/", headers={"Cookie": cookie})
        yield self.request_page("GET", "/credentials-updated")
        for _ in range(protection.FAILURES_BEFORE_CHALLENGE):
            self.sign_in("operator", "Wrong-Password-1!")
        yield self.request_page("GET", "/login")

    def test_every_script_is_in_the_policy_and_the_cdn_has_integrity(self):
        for status, headers, page in self.pages():
            self.assertEqual(status, 200)
            directive = re.search(r"script-src ([^;]*)", headers["Content-Security-Policy"]).group(1)
            self.assertNotIn("unsafe-inline", directive)
            allowed = directive.split()
            assets = _PageScripts(page)
            self.assertIsNone(assets.current, "Unclosed script")
            self.assertEqual(assets.handlers, [])
            external = list(assets.cdn_links)
            for attrs, code in assets.scripts:
                if "src" in attrs:
                    self.assertIn(attrs["src"], allowed)
                    external.append(attrs)
                else:
                    fingerprint = base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
                    self.assertIn(f"'sha256-{fingerprint}'", allowed, code[:80])
            for attrs in external:
                self.assertRegex(attrs.get("integrity") or "", r"^sha384-[A-Za-z0-9+/]{64}\Z")
                self.assertEqual(attrs.get("crossorigin"), "anonymous")


class TestLogLines(_Dashboard):
    def lines(self, captured, snippet: str) -> list:
        return [line for line in captured.output if snippet in line]

    def test_reaching_the_cap_leaves_a_single_line(self):
        with self.assertLogs(logs.get_logger(), level="WARNING") as captured:
            for _ in range(protection.ATTEMPTS_PER_WINDOW + 4):
                self.sign_in("operator", "Wrong-Password-1!")
            for _ in range(protection.ATTEMPTS_PER_WINDOW + 4):
                self.request_page("GET", "/api/status", headers=basic("operator", "Wrong-Password-1!"))
        self.assertEqual(len(self.lines(captured, "attempt cap reached, from 127.0.0.1")), 1)
        self.assertEqual(len(self.lines(captured, "attempt cap reached at the Basic door")), 1)

    def test_a_refused_challenge_leaves_a_log_line(self):
        with self.assertLogs(logs.get_logger(), level="WARNING") as captured:
            for _ in range(protection.FAILURES_BEFORE_CHALLENGE + 1):
                self.sign_in("operator", "Wrong-Password-1!")
        self.assertEqual(len(self.lines(captured, "challenge refused")), 1)


class TestOwnerOnlyFiles(unittest.TestCase):
    def mode(self, path: str) -> int:
        return stat.S_IMODE(os.stat(path).st_mode)

    def test_the_log_is_created_and_stays_0600(self):
        recorder = logging.getLogger(logs.SLUG)
        previous_handlers = list(recorder.handlers)
        previous = os.umask(0o022)
        self.addCleanup(os.umask, previous)
        for exists in (False, True):
            with self.subTest(exists=exists), tempfile.TemporaryDirectory() as folder:
                path = os.path.join(folder, logs.LOG_FILE_NAME)
                if exists:
                    with open(path, "w", encoding="utf-8"):
                        pass
                    os.chmod(path, 0o644)
                with unittest.mock.patch.object(logs, "_logger", None), \
                        unittest.mock.patch.dict(os.environ, {"LOG_DIR": folder, "LOG_TO_STDOUT": "0"}):
                    logs.setup_logging()
                try:
                    self.assertEqual(self.mode(path), 0o600)
                finally:
                    for new_value in list(recorder.handlers):
                        new_value.close()
                    recorder.handlers[:] = previous_handlers

    def test_the_preference_db_does_not_change_the_target_of_a_link(self):
        with tempfile.TemporaryDirectory() as folder:
            target, link = os.path.join(folder, "someone-elses"), os.path.join(folder, prefs.PREFS_FILE_NAME)
            with open(target, "w", encoding="utf-8"):
                pass
            os.chmod(target, 0o644)
            os.symlink(target, link)
            prefs.get_preference(link, "anything")
            self.assertEqual(self.mode(target), 0o644)


class TestDiscoveryDoesNotLoopBack(unittest.TestCase):
    def test_an_external_provider_cannot_send_to_loopback(self):
        from litellm_rtksync.oidc_transport import redirect_target as follow

        for target in ("http://127.0.0.1:9/x", "http://localhost/x", "https://127.0.0.1/x"):
            with self.subTest(target=target):
                self.assertIsNone(follow("https://idp.example/.well-known/openid-configuration", target))
        self.assertIsNotNone(follow("http://127.0.0.1:8/a", "http://127.0.0.1:9/b"))


class TestSsoHasItsOwnWindow(_Dashboard):
    def test_a_cross_site_embed_neither_starts_the_flow_nor_counts(self):
        self.enable_sso()
        for extra in ({"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Dest": "image"},
                      {"Sec-Fetch-Site": "same-site", "Sec-Fetch-Dest": "iframe"}):
            status = self.request_page("GET", "/sso/oidc/start", headers=extra)[0]
            self.assertEqual(status, 403, extra)
        self.assertEqual(protection._attempts, {})

    def test_a_flood_of_sso_returns_does_not_close_the_password_form(self):
        self.enable_sso()
        embedded = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Dest": "image"}
        for _ in range(protection.ATTEMPTS_PER_WINDOW * 2):
            self.request_page("GET", "/sso/oidc/callback?code=x&state=y", headers=embedded)
        self.assertEqual(self.sign_in("operator", PASSWORD)[0], 302)


    def test_another_site_cannot_spend_the_sso_ceiling_through_the_return_routes(self):
        self.enable_sso()
        for method, route, dest in (("GET", "/sso/oidc/callback?code=x&state=y", "image"),
                                    ("POST", "/sso/saml/acs", "iframe")):
            embedded = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Dest": dest}
            status = self.request_page(method, route, headers=embedded)[0]
            self.assertEqual(status, 403, route)
        self.assertEqual(protection._attempts, {})
        # The provider brings the browser back as a top-level document.
        returned = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Dest": "document"}
        self.assertNotEqual(self.request_page("GET", "/sso/oidc/callback?code=x&state=y", headers=returned)[0], 403)


class TestSignOutOnlyFromThePanel(_Dashboard):
    def test_over_plain_http_a_get_needs_a_referer_of_this_panel(self):
        # No Origin and no Sec-Fetch: what a browser sends to a LAN address.
        cookie = self.session()
        for extra in ({"Referer": "http://127.0.0.1:3000/page"}, {}):
            status = self.request_page("GET", "/logout", headers=dict({"Cookie": cookie}, **extra))[0]
            self.assertEqual(status, 403, extra)
        self.assertEqual(self.request_page("GET", "/api/status", headers={"Cookie": cookie})[0], 200)
        own = {"Cookie": cookie, "Referer": f"http://127.0.0.1:{self.port}/"}
        self.assertEqual(self.request_page("GET", "/logout", headers=own)[0], 302)
        self.assertEqual(self.request_page("GET", "/api/status", headers={"Cookie": cookie})[0], 401)
    def test_another_port_of_the_same_site_cannot_end_the_session(self):
        cookie = self.session()
        outsiders = (("GET", {"Sec-Fetch-Site": "same-site"}),
                     ("POST", {"Sec-Fetch-Site": "same-site", "Origin": "http://127.0.0.1:3000"}))
        for method, extra in outsiders:
            status = self.request_page(method, "/logout", "", dict({"Cookie": cookie}, **extra))[0]
            self.assertEqual(status, 403, method)
        self.assertEqual(self.request_page("GET", "/api/status", headers={"Cookie": cookie})[0], 200)

    def test_a_typed_address_still_signs_out(self):
        cookie = self.session()
        self.assertEqual(self.request_page("GET", "/logout", headers={"Cookie": cookie, "Sec-Fetch-Site": "none"})[0], 302)
        self.assertEqual(self.request_page("GET", "/api/status", headers={"Cookie": cookie})[0], 401)


if __name__ == "__main__":
    unittest.main()
