"""A paginação chega ao navegador: `?pag_<grid>=2` mostra a segunda página.

`paginacao.py` e `render.py` já sabiam paginar, e os testes deles chamam o
renderizador direto. Faltava o `web.py` entregar a query string a ele: pelo
HTTP, o link da página 2 recarregava sempre a primeira. Estes testes sobem o
servidor e pedem a página como o navegador pede.
"""

import base64
import re
import tempfile
import time
import unittest
import urllib.request

from litellm_rtksync import paginacao
from litellm_rtksync.config import Settings
from litellm_rtksync.web import DashboardHandler, start_web

# Mais que uma página e menos que duas: a segunda existe e não está cheia.
TOTAL = paginacao.POR_PAGINA + 2


class ClienteFalso:
    """Proxy de mentira com mais chaves do que cabem numa página."""

    def health(self):
        return True

    def list_keys(self):
        return [{"key_alias": f"chave-pag-{i:02d}", "rpm_limit": 60} for i in range(1, TOTAL + 1)]

    def list_teams(self):
        return []

    def list_models(self):
        return [{"model_name": "gpt-4o", "litellm_params": {"model": "openai/gpt-4o"}}]


class MotorFalso:
    def __init__(self, settings):
        self.settings = settings
        self.client = ClienteFalso()

    def sync_all(self):
        from litellm_rtksync.gateway import SyncEngine

        return SyncEngine(self.settings, client=self.client).sync_all()


class TestPaginacaoPeloHttp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.settings = Settings(
            litellm_url="http://proxy:4000",
            data_dir=cls.tmp.name,
            web_host="127.0.0.1",
            web_port=0,
            validate_credentials=False,
        )
        recuperacao, _ = cls.settings.ensure_recovery_hash()
        cls.auth = base64.b64encode(f"admin:{recuperacao}".encode()).decode()
        cls.servidor = start_web(cls.settings, MotorFalso(cls.settings))
        cls.base_url = f"http://127.0.0.1:{cls.servidor.server_port}"
        time.sleep(0.4)

    @classmethod
    def tearDownClass(cls):
        agendador = getattr(cls.servidor, "cron_scheduler", None)
        if agendador is not None:
            agendador.stop()
        cls.servidor.shutdown()
        cls.servidor.server_close()
        DashboardHandler.last_cycle = {}
        DashboardHandler.cron_scheduler = None
        cls.tmp.cleanup()

    def _nomes(self, caminho: str) -> set:
        req = urllib.request.Request(self.base_url + caminho)
        req.add_header("Authorization", f"Basic {self.auth}")
        with urllib.request.urlopen(req, timeout=8) as resp:
            corpo = resp.read().decode("utf-8")
        return set(re.findall(r"chave-pag-\d\d", corpo))

    def test_the_second_page_shows_the_rows_the_first_one_does_not(self):
        primeira = self._nomes("/")
        segunda = self._nomes("/?pag_chaves=2")
        self.assertEqual(len(primeira), paginacao.POR_PAGINA)
        self.assertEqual(len(segunda), TOTAL - paginacao.POR_PAGINA)
        self.assertFalse(primeira & segunda, "a página 2 repetiu linhas da página 1")

    def test_the_page_of_another_grid_does_not_move_this_one(self):
        self.assertEqual(self._nomes("/?pag_modelos=2"), self._nomes("/"))


if __name__ == "__main__":
    unittest.main()
