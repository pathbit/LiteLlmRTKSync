"""`GET /api/status` diz se o gateway respondeu, sem mudar o que `status` significa.

`status` continua sendo "online": quer dizer que ESTE serviço respondeu, e há
monitor que depende disso. Faltava a outra metade, o gateway atrás dele. O
campo `gatewayReachable` traz o resultado da mesma sondagem do `/healthz`:
`true` ou `false` (ou `null`, se nenhum endereço de gateway estiver configurado).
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


class ClienteFalso:
    """Proxy de mentira: responde, ou não, conforme o teste pede."""

    def __init__(self, responde: bool):
        self.responde = responde

    def health(self):
        return self.responde

    def list_keys(self):
        return []

    def list_teams(self):
        return []

    def list_models(self):
        return []


class MotorFalso:
    def __init__(self, settings, responde: bool):
        self.settings = settings
        self.client = ClienteFalso(responde)

    def sync_all(self):
        from litellm_rtksync.gateway import SyncEngine

        return SyncEngine(self.settings, client=self.client).sync_all()


class TestStatusDizSeOGatewayResponde(unittest.TestCase):
    def setUp(self):
        web_server._gateway_probe_cache.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.servidor = None

    def tearDown(self):
        if self.servidor is not None:
            agendador = getattr(self.servidor, "cron_scheduler", None)
            if agendador is not None:
                agendador.stop()
            self.servidor.shutdown()
            self.servidor.server_close()
        DashboardHandler.last_cycle = {}
        DashboardHandler.cron_scheduler = None
        web_server._gateway_probe_cache.clear()
        self.tmp.cleanup()

    def _status(self, responde: bool) -> dict:
        settings = Settings(
            litellm_url="http://proxy-do-teste:4000",
            data_dir=self.tmp.name,
            web_host="127.0.0.1",
            web_port=0,
            validate_credentials=False,
        )
        recuperacao, _ = settings.ensure_recovery_hash()
        self.servidor = start_web(settings, MotorFalso(settings, responde))
        time.sleep(0.3)
        req = urllib.request.Request(f"http://127.0.0.1:{self.servidor.server_port}/api/status")
        req.add_header(
            "Authorization", "Basic " + base64.b64encode(f"admin:{recuperacao}".encode()).decode()
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def test_a_gateway_that_answers_is_reachable(self):
        dados = self._status(responde=True)
        self.assertIs(dados["gatewayReachable"], True)
        self.assertEqual(dados["status"], "online")

    def test_a_gateway_that_does_not_answer_is_not_reachable(self):
        dados = self._status(responde=False)
        self.assertIs(dados["gatewayReachable"], False)
        # `status` fala deste serviço, que respondeu.
        self.assertEqual(dados["status"], "online")


if __name__ == "__main__":
    unittest.main()
