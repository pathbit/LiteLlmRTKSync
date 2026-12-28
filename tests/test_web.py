"""Surface of the dashboard: authentication, CSRF, headers and leaks.

The same rules as the sibling projects, because they were learned the same way:

- the body of the 401 is what the browser shows when **ESC** is pressed on the
  Basic Auth dialog, so it cannot teach any credential;
- the security headers apply to **every** response, not only to the main page;
- a POST from another origin arrives with Basic Auth attached by the browser
  itself, so it needs to be refused;
- `unlimited` never appears: an undeclared expiry is an undeclared expiry.
"""

import base64
import re
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from litellm_rtksync.config import Settings
from litellm_rtksync.models import VirtualKeyRecord
from litellm_rtksync.render import render_keys_table
from litellm_rtksync.web import DashboardHandler, start_web

SECRET_TOKEN = "sk-KEY-SECRET-THAT-MUST-NOT-LEAK"


class NoFollowRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class FakeClient:
    """Fake proxy: the test is about the dashboard, not the network."""

    def health(self):
        return True

    def list_keys(self):
        return [
            {"key_alias": "production", "team_id": "t1", "rpm_limit": 600, "spend": 1.5},
            {"token": SECRET_TOKEN, "team_id": "t1", "rpm_limit": 10},
        ]

    def list_teams(self):
        return [{"team_id": "t1", "team_alias": "team-restricted", "rpm_limit": 60}]

    def list_models(self):
        return [{"model_name": "gpt-4o", "litellm_params": {"model": "openai/gpt-4o",
                                                            "api_key": SECRET_TOKEN}}]


class FakeEngine:
    def __init__(self, settings):
        self.settings = settings
        self.client = FakeClient()

    def sync_all(self):
        from litellm_rtksync.gateway import SyncEngine

        real = SyncEngine(self.settings, client=self.client)
        return real.sync_all()


class TestDashboard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.settings = Settings(
            litellm_url="http://proxy:4000",
            data_dir=cls.tmp.name,
            web_host="127.0.0.1",
            web_port=0,
            validate_credentials=False,
            platform_rpm_limit=1000,
        )
        cls.recovery, _ = cls.settings.ensure_recovery_hash()
        cls.server = start_web(cls.settings, FakeEngine(cls.settings))
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.SAME_ORIGIN = {"Origin": cls.base_url, "Sec-Fetch-Site": "same-origin"}
        time.sleep(0.4)

    @classmethod
    def tearDownClass(cls):
        scheduler = getattr(cls.server, "cron_scheduler", None)
        if scheduler is not None:
            scheduler.stop()
        cls.server.shutdown()
        cls.server.server_close()
        DashboardHandler.last_cycle = {}
        DashboardHandler.cron_scheduler = None
        cls.tmp.cleanup()

    # -- helpers ------------------------------------------------------------

    def auth_header(self, cred=None):
        cred = cred or f"admin:{self.recovery}"
        return {"Authorization": "Basic " + base64.b64encode(cred.encode()).decode()}

    def fetch(self, path, cred=None, authenticated=True):
        req = urllib.request.Request(self.base_url + path)
        if authenticated:
            for k, v in self.auth_header(cred).items():
                req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                return resp.status, resp.read().decode(), resp.headers
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read().decode(), e.headers

    def post(self, path, body=b"", headers=None):
        req = urllib.request.Request(self.base_url + path, data=body, method="POST")
        for k, v in self.auth_header().items():
            req.add_header(k, v)
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        opener = urllib.request.build_opener(NoFollowRedirects)
        try:
            with opener.open(req, timeout=8) as resp:
                return resp.status, resp.headers.get("Location", "")
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.headers.get("Location", "")

    # -- authentication -----------------------------------------------------

    def test_the_panel_requires_credentials(self):
        status, _, _ = self.fetch("/", authenticated=False)
        self.assertEqual(status, 401)

    def test_the_401_body_never_teaches_a_credential(self):
        """It is exactly what the browser shows when ESC is pressed."""
        _, body, _ = self.fetch("/", authenticated=False)
        lowered = body.lower()
        for forbidden in ("senha padr", "default password", "admin / ", "admin:"):
            self.assertNotIn(forbidden, lowered)
        self.assertNotIn(self.recovery, body)

    def test_a_wrong_password_is_rejected(self):
        status, _, _ = self.fetch("/", cred="admin:wrong-x9")
        self.assertEqual(status, 401)

    def test_the_recovery_credential_opens_the_panel(self):
        status, _, _ = self.fetch("/")
        self.assertEqual(status, 200)

    def test_healthz_needs_no_credential(self):
        status, _, _ = self.fetch("/healthz", authenticated=False)
        self.assertEqual(status, 200)

    def test_the_credentials_updated_page_is_served_before_auth(self):
        """Otherwise, changing the password would end in a raw 401: the browser still sends the old one."""
        status, _, _ = self.fetch("/credentials-updated", authenticated=False)
        self.assertEqual(status, 200)

    # -- headers ------------------------------------------------------------

    REQUIRED_HEADERS = ("Referrer-Policy", "X-Content-Type-Options",
                    "X-Frame-Options", "Content-Security-Policy")

    def test_every_response_carries_the_security_headers(self):
        for path, authenticated in (("/", True), ("/", False),
                                     ("/credentials-updated", False),
                                     ("/api/status", True), ("/api/cron-status", True),
                                     ("/healthz", False)):
            with self.subTest(path=path, authenticated=authenticated):
                _, _, headers = self.fetch(path, authenticated=authenticated)
                for name in self.REQUIRED_HEADERS:
                    self.assertIsNotNone(headers.get(name), f"{name} missing in {path}")

    def test_no_header_is_emitted_twice(self):
        _, _, headers = self.fetch("/")
        for name in self.REQUIRED_HEADERS:
            self.assertEqual(len(headers.get_all(name) or []), 1, f"{name} duplicated")

    def test_the_policy_allows_only_what_the_page_loads(self):
        _, _, headers = self.fetch("/")
        csp = headers.get("Content-Security-Policy")
        self.assertIn("https://cdn.jsdelivr.net", csp)
        self.assertIn("https://fonts.gstatic.com", csp)
        self.assertIn("connect-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("form-action 'self'", csp)

    # -- CSRF ---------------------------------------------------------------

    def test_a_cross_origin_post_is_refused_with_a_notice_not_a_bare_403(self):
        status, target = self.post(
            "/actions/refresh",
            headers={"Origin": "https://malicious-example.invalid",
                        "Sec-Fetch-Site": "cross-site"},
        )
        self.assertEqual(status, 303)
        self.assertIn("tone=danger", target)

    def test_a_same_origin_post_is_accepted(self):
        status, _ = self.post(
            "/actions/refresh",
            headers={"Origin": self.base_url, "Sec-Fetch-Site": "same-origin"},
        )
        self.assertEqual(status, 303)

    def test_a_matching_origin_wins_over_an_unexpected_fetch_site(self):
        """An unexpected Sec-Fetch-Site value cannot refuse a legitimate POST."""
        status, target = self.post(
            "/actions/refresh",
            headers={"Origin": self.base_url, "Sec-Fetch-Site": "value-we-do-not-know"},
        )
        self.assertEqual(status, 303)
        self.assertNotIn("tone=danger", target)

    # -- password policy ----------------------------------------------------

    def test_a_weak_password_is_refused_listing_every_broken_rule(self):
        status, target = self.post(
            "/actions/credentials", b"user=admin&password=abc",
            {"Origin": self.base_url, "Sec-Fetch-Site": "same-origin",
             "Content-Type": "application/x-www-form-urlencoded"},
        )
        self.assertEqual(status, 303)
        self.assertIn("tone=danger", target)

    # -- leaks --------------------------------------------------------------

    def test_the_page_never_carries_a_provider_key_or_a_token(self):
        _, body, _ = self.fetch("/")
        self.assertNotIn(SECRET_TOKEN, body)
        self.assertIsNone(re.search(r"sk-[A-Za-z0-9_-]{20}", body))

    def test_the_json_endpoint_projects_counters_only(self):
        _, body, _ = self.fetch("/api/status")
        self.assertNotIn(SECRET_TOKEN, body)
        for forbidden in ("token", "api_key", "apiKey", "master"):
            self.assertNotIn(forbidden, body)

    def test_the_page_never_claims_an_unlimited_validity(self):
        _, body, _ = self.fetch("/")
        self.assertNotIn("unlimited", body.lower())
        self.assertNotIn("unlimit", body.lower())

    def test_the_page_uses_icon_fonts_and_no_emoji(self):
        _, body, _ = self.fetch("/")
        self.assertIn("bootstrap-icons", body)
        emojis = re.findall(r"[\U0001F300-\U0001FAFF\U00002600-\U000027BF]", body)
        self.assertEqual(emojis, [], f"emojis on the page: {emojis}")

    # -- scheduler actions --------------------------------------------------

    def test_the_panel_serves_the_same_actions_as_its_siblings(self):
        """The top bar has three controls in the three dashboards, in this order.

        `/actions/refresh` is gone: reloading the page and running the cycle became a
        single button ("Sync now"), because two neighboring buttons that seem to do the
        same thing make the operator choose in the dark. The credentials modal is still
        served, but from the footer — changing your own password is not a sync action
        and does not belong in that bar.
        """
        _, body, _ = self.fetch("/")
        for action in ("/actions/language", "/actions/cron", "/logout",
                     "/actions/test-gateway", "/actions/credentials"):
            self.assertIn(f'action="{action}"', body, f"{action} is not on the page")
        self.assertNotIn(
            'action="/actions/refresh"',
            body,
            "reloading became part of Sync now itself",
        )

    def test_there_is_only_one_route_that_runs_a_cycle(self):
        """`/actions/synchronize` was merged into `/actions/cron`, as in the siblings.

        Two routes for the same action gave two buttons that did the same thing, and the
        cycle fired by the first one did not enter the scheduler history — the screen
        showed "no cycle has run" right after running one.
        """
        _, body, _ = self.fetch("/")
        self.assertNotIn("/actions/synchronize", body)
        status, _ = self.post("/actions/synchronize", headers=self.SAME_ORIGIN)
        self.assertEqual(status, 404)

    def test_the_header_primary_button_runs_the_scheduler_cycle(self):
        """The primary button of the header is the same as in the siblings and points to cron."""
        _, body, _ = self.fetch("/")
        self.assertIn('<form method="post" action="/actions/cron" class="m-0">\n'
                      '          <button class="btn btn-primary btn-sm" type="submit">', body)

    def test_triggering_the_scheduler_answers_with_a_notice(self):
        status, target = self.post("/actions/cron", headers=self.SAME_ORIGIN)
        self.assertEqual(status, 303)
        self.assertIn("tone=success", target)
        self.assertIn("notice=", target)

    def test_refreshing_only_reloads_and_does_not_claim_a_cycle_ran(self):
        """`/actions/refresh` reloads the screen; what inspects is `/actions/cron`."""
        status, target = self.post("/actions/refresh", headers=self.SAME_ORIGIN)
        self.assertEqual(status, 303)
        self.assertIn("tone=info", target)

    def test_the_scheduler_history_records_the_runs(self):
        import json

        self.post("/actions/cron", headers=self.SAME_ORIGIN)
        _, body, _ = self.fetch("/api/cron-status")
        state = json.loads(body)
        self.assertGreaterEqual(state["totalRuns"], 1)
        self.assertGreaterEqual(len(state["history"]), 1)
        # The dashboard cycle inspects 2 keys and 1 model of the fake proxy.
        self.assertEqual(state["history"][0]["totalInspected"], 3)
        # And it finds the limit incoherence that FakeClient plants.
        self.assertGreaterEqual(state["history"][0]["findingsCount"], 1)

    def test_the_scheduler_status_never_carries_a_key(self):
        self.post("/actions/cron", headers=self.SAME_ORIGIN)
        _, body, _ = self.fetch("/api/cron-status")
        self.assertNotIn(SECRET_TOKEN, body)
        self.assertIsNone(re.search(r"sk-[A-Za-z0-9_-]{20}", body))

    def test_the_history_modal_is_on_the_page(self):
        _, body, _ = self.fetch("/")
        self.assertIn('id="historyModal"', body)
        self.assertIn('data-bs-target="#historyModal"', body)

    # -- content ------------------------------------------------------------

    def test_each_row_offers_a_detail_modal(self):
        """Same pattern as the siblings: narrow column with (i), detail spelled out."""
        _, body, _ = self.fetch("/")
        for target in ("key-detail-0", "model-detail-0"):
            self.assertIn(f'data-bs-target="#{target}"', body, f"(i) button of {target} missing")
            self.assertIn(f'id="{target}"', body, f"modal {target} missing")

    def test_no_detail_modal_is_nested_inside_a_table(self):
        """A `<div>` inside `<tbody>` is invalid HTML, and the browser moves it on its own.

        The modal needs to come out AFTER `</table>`; inside it, Bootstrap would end up
        with the dialog reassembled in a place nobody wrote.
        """
        _, body, _ = self.fetch("/")
        for table_html in re.findall(r"<table\b.*?</table>", body, re.S):
            self.assertNotIn("modal fade", table_html, "modal declared inside the table")

    def test_the_detail_modal_never_carries_a_key_or_a_token(self):
        _, body, _ = self.fetch("/")
        snippet = body[body.find('id="key-detail-0"'):]
        self.assertNotIn(SECRET_TOKEN, snippet)

    def test_the_limit_finding_reaches_the_screen(self):
        _, body, _ = self.fetch("/")
        self.assertIn("above the cap", body)

    def test_a_key_without_an_alias_is_shown_masked(self):
        _, body, _ = self.fetch("/")
        self.assertIn("…" + SECRET_TOKEN[-6:], body)

    def test_the_team_column_shows_the_alias_not_the_raw_id(self):
        # The limit finding already mentioned 'team-restricted'; the table next to it
        # showed 't1'. Same data, two names on the same screen.
        _, body, _ = self.fetch("/")
        self.assertIn("team-restricted", body)
        self.assertIn('title="t1"', body,
                      "the id has to remain accessible to match screen and API")

    def test_login_cookie_with_x_forwarded_proto_includes_secure(self):
        """When behind an HTTPS reverse proxy (X-Forwarded-Proto: https), cookies must be Secure."""
        import http.client
        import urllib.parse
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3.0)
        body = urllib.parse.urlencode({"username": "admin", "password": self.recovery})
        conn.request("POST", "/login", body=body, headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "X-Forwarded-Proto": "https",
        })
        resp = conn.getresponse()
        self.assertEqual(resp.status, 302)
        cookie = resp.headers.get("Set-Cookie", "")
        self.assertIn("; Secure", cookie)
        conn.close()

    def test_login_cookie_without_x_forwarded_proto_no_secure(self):
        """When accessed over local plain HTTP without reverse proxy, cookies omit Secure."""
        import http.client
        import urllib.parse
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3.0)
        body = urllib.parse.urlencode({"username": "admin", "password": self.recovery})
        conn.request("POST", "/login", body=body, headers={
            "Content-Type": "application/x-www-form-urlencoded",
        })
        resp = conn.getresponse()
        self.assertEqual(resp.status, 302)
        cookie = resp.headers.get("Set-Cookie", "")
        self.assertNotIn("Secure", cookie)
        conn.close()


class TestTeamLabel(unittest.TestCase):
    """The team alias in the keys table.

    LiteLLM's `/key/list` always returns `team_alias` null — measured against the
    real proxy, including with `include_team_keys=true`. The alias only exists in
    `/team/list`, so the screen depends on a join that the dashboard has to do.
    No server: it is pure render and a method call with a fake object.
    """

    def keys(self, *team_ids):
        return [VirtualKeyRecord({"key_alias": f"k{i}", "team_id": t})
                for i, t in enumerate(team_ids)]

    def test_the_alias_replaces_the_id_when_the_map_has_it(self):
        html = render_keys_table(self.keys("t1"), 900, "en", {"t1": "team-restricted"})
        self.assertIn("team-restricted", html)
        self.assertIn('title="t1"', html)

    def test_an_unknown_team_falls_back_to_the_id(self):
        # Key of a team that /team/list did not return: showing the id is right,
        # inventing a label is not.
        html = render_keys_table(self.keys("t-ghost"), 900, "en", {"t1": "team-restricted"})
        self.assertIn("t-ghost", html)

    def test_no_map_at_all_keeps_the_previous_behaviour(self):
        html = render_keys_table(self.keys("t1"), 900, "en")
        self.assertIn("t1", html)

    def test_a_key_without_a_team_says_so_instead_of_showing_nothing(self):
        html = render_keys_table(self.keys(None), 900, "en")
        self.assertIn("Not declared", html)

    def test_the_alias_also_reaches_the_detail_modal(self):
        html = render_keys_table(self.keys("t1"), 900, "en", {"t1": "team-restricted"})
        modal = html[html.find('id="key-detail-0"'):]
        self.assertIn("team-restricted", modal)

    def build_state(self, client):
        """Calls `collect_dashboard_state` with a minimal object in place of the handler.

        The handler is a `BaseHTTPRequestHandler`: really instantiating it would require
        a socket. The method only uses these attributes, so offering them is enough.
        """
        engine = type("Engine", (), {"client": client})()
        stub = type("Stub", (), {
            "engine": engine,
            "settings": None,
            "cron_scheduler": None,
            "run_cycle": lambda self: {"details": []},
            "gateway_url": lambda self: "http://gateway.invalid:4000",
            "probe_gateway": lambda self: True,
        })()
        previous = DashboardHandler.last_cycle
        DashboardHandler.last_cycle = {"details": []}
        try:
            return DashboardHandler.collect_dashboard_state(stub)
        finally:
            DashboardHandler.last_cycle = previous

    def test_the_panel_builds_the_map_from_team_list(self):
        state = self.build_state(FakeClient())
        self.assertEqual(state["team_aliases"], {"t1": "team-restricted"})

    def test_a_team_without_an_alias_maps_to_its_own_id(self):
        class WithoutAlias(FakeClient):
            def list_teams(self):
                return [{"team_id": "t9", "team_alias": None}]

        self.assertEqual(self.build_state(WithoutAlias())["team_aliases"], {"t9": "t9"})

    def test_a_broken_team_route_does_not_take_the_page_down(self):
        # A proxy version without /team/list cannot erase the keys table.
        class BrokenRoute(FakeClient):
            def list_teams(self):
                raise RuntimeError("/team/list unavailable")

        state = self.build_state(BrokenRoute())
        self.assertEqual(state["team_aliases"], {})
        self.assertTrue(state["keys"], "the keys need to survive the broken route")


if __name__ == "__main__":
    unittest.main()
