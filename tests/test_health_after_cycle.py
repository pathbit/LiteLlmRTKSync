"""O `/healthz` não fica preso ao que a sondagem viu ANTES do ciclo.

A sondagem ao gateway é memorizada por 30 s. Na partida, o healthcheck chega
antes da primeira leitura administrativa: só o liveliness respondeu, a sondagem
diz "sim" e esse "sim" ficava guardado. O ciclo terminava logo depois com a
master key recusada, e o `/healthz` seguia respondendo 200 (e o cartão ONLINE)
até a memória vencer. Medido na bancada ao vivo: 200 por 30 s com a chave errada.

O ciclo agora descarta a sondagem memorizada, nos dois sentidos: o "sim" antigo
não sobrevive a uma leitura recusada, e o "não" antigo não sobrevive a uma
leitura que deu certo.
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
        "keys": [{"key_alias": "chave-ok", "rpm_limit": 5}],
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
    """Responde como a variante em vigor; o teste troca a variante no meio."""

    def __init__(self, variant):
        self.variant = variant

    def __call__(self, request, timeout=None):
        path = urlsplit(request.full_url).path
        status, body = self.variant.get(path) or self.variant["*"]
        if status >= 400:
            raise urllib.error.HTTPError(request.full_url, status, "erro", {}, None)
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
            litellm_url="http://proxy-do-teste:4000",
            master_key="sk-master-falsa",
            data_dir=self.tmp.name,
            web_host="127.0.0.1",
            web_port=0,
            validate_credentials=False,
            # Sem o laço automático: o teste decide quando o ciclo roda.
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
            return error.code, error.read()

    def test_a_probe_from_before_the_cycle_does_not_outlive_a_refused_key(self):
        self.start_server(MASTER_KEY_REFUSED)
        # Antes de qualquer leitura administrativa vale só o liveliness.
        self.assertEqual(self.healthz(), (200, b"OK"))

        digest = self.server.execute_cycle()
        self.assertFalse(digest["success"])

        # Logo depois do ciclo, sem esperar a memória da sondagem vencer.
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
        client = GatewayClient("http://proxy-do-teste:4000", "sk-master-falsa", opener=None)

        def slow_liveliness(path, *a, **k):
            # Enquanto o liveliness "viaja", o ciclo anota a leitura recusada.
            client._record_read("/key/list", disproven=True)
            return "I'm alive!"

        client._get = slow_liveliness
        self.assertFalse(client.health())


if __name__ == "__main__":
    unittest.main()
