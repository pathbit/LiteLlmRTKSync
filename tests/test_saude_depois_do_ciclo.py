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

VIVO = b'"I\'m alive!"'
PROXY_QUE_ATENDE = {
    "/health/liveliness": (200, VIVO),
    "/key/list": (200, json.dumps({
        "keys": [{"key_alias": "chave-ok", "rpm_limit": 5}],
        "total_count": 1, "current_page": 1, "total_pages": 1,
    }).encode()),
    "/team/list": (200, b"[]"),
    "/model/info": (200, b'{"data": []}'),
    "*": (404, b'{"detail":"Not Found"}'),
}
MASTER_KEY_RECUSADA = {
    "/health/liveliness": (200, VIVO),
    "*": (401, b'{"error":{"message":"Authentication Error","code":"401"}}'),
}


class Resposta:
    status = 200

    def __init__(self, corpo):
        self.corpo = corpo

    def read(self, *a):
        corpo, self.corpo = self.corpo, b""
        return corpo

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class ProxyDeMentira:
    """Responde como a variante em vigor; o teste troca a variante no meio."""

    def __init__(self, variante):
        self.variante = variante

    def __call__(self, request, timeout=None):
        caminho = urlsplit(request.full_url).path
        status, corpo = self.variante.get(caminho) or self.variante["*"]
        if status >= 400:
            raise urllib.error.HTTPError(request.full_url, status, "erro", {}, None)
        return Resposta(corpo)


class TestSaudeDepoisDoCiclo(unittest.TestCase):
    def setUp(self):
        web_server._gateway_probe_cache.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.servidor = None

    def tearDown(self):
        if self.servidor is not None:
            self.servidor.cron_scheduler.stop()
            self.servidor.shutdown()
            self.servidor.server_close()
        DashboardHandler.last_cycle = {}
        DashboardHandler.cron_scheduler = None
        web_server._gateway_probe_cache.clear()
        self.tmp.cleanup()

    def subir(self, variante):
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
        self.proxy = ProxyDeMentira(variante)
        cliente = GatewayClient(settings.litellm_url, settings.master_key, opener=self.proxy)
        self.servidor = start_web(settings, SyncEngine(settings, client=cliente))
        time.sleep(0.2)

    def healthz(self):
        url = f"http://127.0.0.1:{self.servidor.server_port}/healthz"
        try:
            with urllib.request.urlopen(url, timeout=8) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as erro:
            return erro.code, erro.read()

    def test_a_probe_from_before_the_cycle_does_not_outlive_a_refused_key(self):
        self.subir(MASTER_KEY_RECUSADA)
        # Antes de qualquer leitura administrativa vale só o liveliness.
        self.assertEqual(self.healthz(), (200, b"OK"))

        resumo = self.servidor.execute_cycle()
        self.assertFalse(resumo["success"])

        # Logo depois do ciclo, sem esperar a memória da sondagem vencer.
        self.assertEqual(self.healthz(), (503, b"LITELLM_UNREACHABLE"))

    def test_a_refusal_from_before_the_cycle_does_not_outlive_a_good_read(self):
        self.subir(MASTER_KEY_RECUSADA)
        self.servidor.execute_cycle()
        self.assertEqual(self.healthz()[0], 503)

        self.proxy.variante = PROXY_QUE_ATENDE
        resumo = self.servidor.execute_cycle()
        self.assertTrue(resumo["success"], resumo.get("errors"))

        self.assertEqual(self.healthz(), (200, b"OK"))


class TestSaudeConfereDeNovoDepoisDoLiveliness(unittest.TestCase):
    def test_a_refusal_that_arrives_while_liveliness_answers_wins(self):
        cliente = GatewayClient("http://proxy-do-teste:4000", "sk-master-falsa", opener=None)

        def liveliness_lento(caminho, *a, **k):
            # Enquanto o liveliness "viaja", o ciclo anota a leitura recusada.
            cliente._anotar_leitura("/key/list", desmentida=True)
            return "I'm alive!"

        cliente._get = liveliness_lento
        self.assertFalse(cliente.health())


if __name__ == "__main__":
    unittest.main()
