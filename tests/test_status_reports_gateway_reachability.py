"""`GET /api/status` says whether the gateway answered, without changing what `status` means.

`status` stays "online": it means THIS service answered, and there are monitors
that depend on that. The other half was missing, the gateway behind it. The
`gatewayReachable` field carries the result of the same probe as `/healthz`:
`true` or `false` (or `null`, if no gateway address is configured).
"""

import base64
import json
import tempfile
import time
import unittest
import urllib.request

from litellm_rtksync import web as web_server
from litellm_rtksync.config import Settings
from litellm_rtksync.web import DashboardHandler, start_web


class FakeClient:
    """Fake proxy: it answers, or not, as the test asks."""

    def __init__(self, respond: bool):
        self.respond = respond

    def health(self):
        return self.respond

    def list_keys(self):
        return []

    def list_teams(self):
        return []

    def list_models(self):
        return []


class FakeEngine:
    def __init__(self, settings, respond: bool):
        self.settings = settings
        self.client = FakeClient(respond)

    def sync_all(self):
        from litellm_rtksync.gateway import SyncEngine

        return SyncEngine(self.settings, client=self.client).sync_all()


class TestStatusSaysWhetherGatewayAnswers(unittest.TestCase):
    def setUp(self):
        web_server._gateway_probe_cache.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.server = None

    def tearDown(self):
        if self.server is not None:
            scheduler = getattr(self.server, "cron_scheduler", None)
            if scheduler is not None:
                scheduler.stop()
            self.server.shutdown()
            self.server.server_close()
        DashboardHandler.last_cycle = {}
        DashboardHandler.cron_scheduler = None
        web_server._gateway_probe_cache.clear()
        self.tmp.cleanup()

    def _status(self, respond: bool) -> dict:
        settings = Settings(
            litellm_url="http://proxy-do-teste:4000",
            data_dir=self.tmp.name,
            web_host="127.0.0.1",
            web_port=0,
            validate_credentials=False,
        )
        recovery, _ = settings.ensure_recovery_hash()
        self.server = start_web(settings, FakeEngine(settings, respond))
        time.sleep(0.3)
        req = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}/api/status")
        req.add_header(
            "Authorization", "Basic " + base64.b64encode(f"admin:{recovery}".encode()).decode()
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def test_a_gateway_that_answers_is_reachable(self):
        data = self._status(respond=True)
        self.assertIs(data["gatewayReachable"], True)
        self.assertEqual(data["status"], "online")

    def test_a_gateway_that_does_not_answer_is_not_reachable(self):
        data = self._status(respond=False)
        self.assertIs(data["gatewayReachable"], False)
        # `status` speaks about this service, which answered.
        self.assertEqual(data["status"], "online")


if __name__ == "__main__":
    unittest.main()
