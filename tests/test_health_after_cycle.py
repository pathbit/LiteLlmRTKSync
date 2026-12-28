"""`/healthz` does not stay stuck on what the probe saw BEFORE the cycle.

The gateway probe is cached for 30 s. At startup, the healthcheck arrives before
the first management read: only liveliness had answered, the probe says "yes"
and that "yes" was kept. The cycle ended right after with the master key refused,
and `/healthz` went on answering 200 (and the card ONLINE) until the cache
expired. Measured on the live test bench: 200 for 30 s with the wrong key.

The cycle now discards the cached probe, in both directions: the old "yes" does
not survive a refused read, and the old "no" does not survive a read that
succeeded.
"""

import json
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from litellm_rtksync import web as web_server
from litellm_rtksync.config import Settings
from litellm_rtksync.gateway import GatewayClient, SyncEngine
from litellm_rtksync.web import DashboardHandler, start_web

ALIVE_BODY = b'"I\'m alive!"'
PROXY_THAT_ANSWERS = {
    "/health/liveliness": (200, ALIVE_BODY),
    "/key/list": (200, json.dumps({
        "keys": [{"key_alias": "key-ok", "rpm_limit": 5}],
        "total_count": 1, "current_page": 1, "total_pages": 1,
    }).encode()),
    "/team/list": (200, b"[]"),
    "/model/info": (200, b'{"data": []}'),
    "*": (404, b'{"detail":"Not Found"}'),
}
MASTER_KEY_REFUSED = {
    "/health/liveliness": (200, ALIVE_BODY),
    "*": (401, b'{"error":{"message":"Authentication Error","code":"401"}}'),
}


class FakeHttpResponse:
    status = 200

    def __init__(self, body):
        self.body = body

    def read(self, *a):
        body, self.body = self.body, b""
        return body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeProxy:
    """Answers like the variant in force; the test swaps the variant midway."""

    def __init__(self, variant):
        self.variant = variant

    def __call__(self, request, timeout=None):
        path = urlsplit(request.full_url).path
        status, body = self.variant.get(path) or self.variant["*"]
        if status >= 400:
            raise urllib.error.HTTPError(request.full_url, status, "error", {}, None)
        return FakeHttpResponse(body)


class TestHealthAfterCycle(unittest.TestCase):
    def setUp(self):
        web_server._gateway_probe_cache.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.server = None

    def tearDown(self):
        if self.server is not None:
            self.server.cron_scheduler.stop()
            self.server.shutdown()
            self.server.server_close()
        DashboardHandler.last_cycle = {}
        DashboardHandler.cron_scheduler = None
        web_server._gateway_probe_cache.clear()
        self.tmp.cleanup()

    def start_server(self, variant):
        settings = Settings(
            litellm_url="http://test-proxy:4000",
            master_key="sk-master-fake",
            data_dir=self.tmp.name,
            web_host="127.0.0.1",
            web_port=0,
            validate_credentials=False,
            # Without the automatic loop: the test decides when the cycle runs.
            cron_enabled=False,
        )
        self.proxy = FakeProxy(variant)
        client = GatewayClient(settings.litellm_url, settings.master_key, opener=self.proxy)
        self.server = start_web(settings, SyncEngine(settings, client=client))
        time.sleep(0.2)

    def healthz(self):
        url = f"http://127.0.0.1:{self.server.server_port}/healthz"
        try:
            with urllib.request.urlopen(url, timeout=8) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.read()

    def test_a_probe_from_before_the_cycle_does_not_outlive_a_refused_key(self):
        self.start_server(MASTER_KEY_REFUSED)
        # Before any management read only liveliness counts.
        self.assertEqual(self.healthz(), (200, b"OK"))

        digest = self.server.execute_cycle()
        self.assertFalse(digest["success"])

        # Right after the cycle, without waiting for the cached probe to expire.
        self.assertEqual(self.healthz(), (503, b"LITELLM_UNREACHABLE"))

    def test_a_refusal_from_before_the_cycle_does_not_outlive_a_good_read(self):
        self.start_server(MASTER_KEY_REFUSED)
        self.server.execute_cycle()
        self.assertEqual(self.healthz()[0], 503)

        self.proxy.variant = PROXY_THAT_ANSWERS
        digest = self.server.execute_cycle()
        self.assertTrue(digest["success"], digest.get("errors"))

        self.assertEqual(self.healthz(), (200, b"OK"))


class TestHealthRechecksAfterLiveliness(unittest.TestCase):
    def test_a_refusal_that_arrives_while_liveliness_answers_wins(self):
        client = GatewayClient("http://test-proxy:4000", "sk-master-fake", opener=None)

        def slow_liveliness(path, *a, **k):
            # While liveliness is "in flight", the cycle records the refused read.
            client._record_read("/key/list", disproven=True)
            return "I'm alive!"

        client._get = slow_liveliness
        self.assertFalse(client.health())


if __name__ == "__main__":
    unittest.main()
