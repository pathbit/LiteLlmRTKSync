"""The gateway card shows a measured status and latency, not the time of a cache read."""

import time
import unittest

from litellm_rtksync import web as web_server


class Client:
    base_url = "http://gateway.invalid:1"

    def health(self):
        time.sleep(0.05)
        return True

    def list_keys(self):
        return []

    list_models = list_teams = list_keys

    def router_settings(self):
        return {}


class Engine:
    client = Client()


class GatewayCard(unittest.TestCase):
    def setUp(self):
        web_server._gateway_probe_cache.clear()
        self.addCleanup(web_server._gateway_probe_cache.clear)

    def handler(self):
        handler = web_server.DashboardHandler.__new__(web_server.DashboardHandler)
        handler.engine = Engine()
        handler.settings = None
        handler.cron_scheduler = None
        previous = web_server.DashboardHandler.last_cycle
        web_server.DashboardHandler.last_cycle = {"details": []}
        self.addCleanup(setattr, web_server.DashboardHandler, "last_cycle", previous)
        return handler

    def test_the_card_shows_what_the_last_probe_measured(self):
        handler = self.handler()
        first = handler.collect_dashboard_state()["gateway"]
        cached = handler.collect_dashboard_state()["gateway"]
        for card in (first, cached):
            self.assertGreaterEqual(card["latencyMs"], 40)


if __name__ == "__main__":
    unittest.main()
