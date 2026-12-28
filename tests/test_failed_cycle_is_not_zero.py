"""What a failed cycle could not count is unknown, never zero.

With the gateway stopped, and after it is back but before the next cycle, the
dashboard used to say "Virtual keys 0 / Teams 0" and `/api/status` gave every
counter as 0, which reads as an empty installation.
"""

import base64
import html
import json
import re
import tempfile
import time
import unittest
import urllib.request

from litellm_rtksync import web as web_server
from litellm_rtksync.config import Settings
from litellm_rtksync.gateway import GatewayError, SyncEngine, status_counters
from litellm_rtksync.i18n import translate
from litellm_rtksync.web import DashboardHandler, start_web

COUNTERS = ("keys", "teams", "models", "expiring", "invalidCredentials", "limitFindings")


class Gateway:
    """A stand-in proxy whose routes can be switched off one by one."""

    def __init__(self):
        self.down = set()

    def _answer(self, route, rows):
        if route in self.down:
            raise GatewayError(f"{route}: proxy unreachable")
        return rows

    def health(self):
        return not self.down

    def list_keys(self):
        return self._answer("/key/list", [{"key_alias": "a"}, {"key_alias": "b"}])

    def list_teams(self):
        return self._answer("/team/list", [{"team_id": "t1", "team_alias": "team"}])

    def list_models(self):
        return self._answer("/model/info", [{"model_name": "m", "litellm_params": {"model": "openai/m"}}])

    def router_settings(self):
        return self._answer("/router/settings", {})

    def stop(self):
        self.down = {"/key/list", "/team/list", "/model/info", "/router/settings"}


class Engine:
    def __init__(self, settings):
        self.settings = settings
        self.client = Gateway()

    def sync_all(self):
        return SyncEngine(self.settings, client=self.client).sync_all()


class FailedCycle(unittest.TestCase):
    def setUp(self):
        web_server._gateway_probe_cache.clear()
        DashboardHandler.last_cycle = {}
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        settings = Settings(litellm_url="http://proxy:4000", data_dir=self.tmp.name, web_host="127.0.0.1",
                            web_port=0, validate_credentials=False, cron_enabled=False)
        password, _ = settings.ensure_recovery_hash()
        self.auth = "Basic " + base64.b64encode(f"admin:{password}".encode()).decode()
        engine = Engine(settings)
        self.gateway = engine.client
        self.server = start_web(settings, engine)
        self.addCleanup(self.stop_server)
        time.sleep(0.3)

    def stop_server(self):
        self.server.cron_scheduler.stop()
        self.server.shutdown()
        self.server.server_close()
        DashboardHandler.last_cycle = {}
        DashboardHandler.cron_scheduler = None
        web_server._gateway_probe_cache.clear()

    def fetch(self, path):
        request = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}{path}",
                                         headers={"Authorization": self.auth})
        with urllib.request.urlopen(request, timeout=8) as response:
            return response.read().decode("utf-8")

    def status(self):
        return json.loads(self.fetch("/api/status"))

    def cards(self):
        """The four counters at the top: virtual keys, teams, expiring, limit findings."""
        return re.findall(r'<div class="metric-value [^"]*">([^<]*)</div>', self.fetch("/?lang=en"))[:4]

    def cycle(self):
        DashboardHandler.execute_cycle()
        web_server._gateway_probe_cache.clear()

    def test_a_successful_cycle_counts(self):
        self.cycle()
        status = self.status()
        self.assertIs(status["lastCycleFailed"], False)
        self.assertEqual((status["keys"], status["teams"], status["models"]), (2, 1, 1))
        self.assertEqual((status["expiring"], status["invalidCredentials"], status["limitFindings"]), (0, 0, 0))

    def test_with_the_gateway_stopped_nothing_is_counted_as_zero(self):
        self.gateway.stop()
        self.cycle()
        status = self.status()
        self.assertIs(status["lastCycleFailed"], True)
        self.assertEqual({name: status[name] for name in COUNTERS}, dict.fromkeys(COUNTERS))
        self.assertEqual(self.cards(), ["—"] * 4)

    def test_back_before_the_next_cycle_the_page_counts_what_it_can_read(self):
        self.gateway.stop()
        self.cycle()
        self.gateway.down = set()
        status = self.status()
        self.assertIs(status["lastCycleFailed"], True)
        self.assertEqual({name: status[name] for name in COUNTERS}, dict.fromkeys(COUNTERS))
        # The tables are read live, so their totals are known; the findings are not.
        self.assertEqual(self.cards(), ["2", "1", "—", "—"])

    def test_one_route_down_leaves_unknown_only_what_it_feeds(self):
        self.gateway.down = {"/team/list"}
        self.cycle()
        status = self.status()
        self.assertIs(status["lastCycleFailed"], True)
        self.assertEqual((status["keys"], status["models"], status["expiring"]), (2, 1, 0))
        self.assertEqual((status["teams"], status["limitFindings"]), (None, None))
        self.assertEqual(self.cards(), ["2", "—", "0", "—"])

    def test_before_the_first_cycle_nothing_is_counted_yet(self):
        status = self.status()
        self.assertIsNone(status["timestamp"])
        self.assertIs(status["lastCycleFailed"], False)
        self.assertEqual({name: status[name] for name in COUNTERS}, dict.fromkeys(COUNTERS))

    def test_a_table_that_could_not_be_read_does_not_say_it_is_empty(self):
        self.gateway.stop()
        page = html.unescape(self.fetch("/?lang=en"))
        for claim in ("keys.empty", "connections.empty", "combos.empty"):
            self.assertNotIn(translate(claim, "en"), page)
        for said in ("keys.unreachable", "models.unreachable", "combos.unreachable"):
            self.assertIn(translate(said, "en"), page)

    def test_a_list_that_was_read_and_is_empty_is_still_called_empty(self):
        self.gateway.list_keys = lambda: []
        page = html.unescape(self.fetch("/?lang=en"))
        for claim in ("keys.empty", "combos.empty"):
            self.assertIn(translate(claim, "en"), page)
        for said in ("keys.unreachable", "combos.unreachable"):
            self.assertNotIn(translate(said, "en"), page)

    def test_without_the_key_list_there_is_no_count_of_keys_per_state(self):
        self.gateway.down = {"/key/list"}
        self.cycle()
        status = self.status()
        self.assertEqual((status["keys"], status["teams"]), (None, 1))
        # Zeros per state would read as an installation without keys.
        self.assertEqual(status["summary"], {})


class UnreadVerdicts(unittest.TestCase):
    def test_a_health_route_that_fails_leaves_the_refused_count_unknown(self):
        class NoVerdicts(Gateway):
            def health_check(self, timeout=None):
                raise GatewayError("/health: proxy unreachable")

        settings = Settings(litellm_url="http://proxy:4000", validate_credentials=True)
        counters = status_counters(SyncEngine(settings, client=NoVerdicts()).sync_all())

        self.assertIsNone(counters["invalidCredentials"])
        self.assertEqual((counters["keys"], counters["models"]), (2, 1))


if __name__ == "__main__":
    unittest.main()
