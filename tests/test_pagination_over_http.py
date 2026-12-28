"""Pagination reaches the browser: `?page_<grid>=2` shows the second page.

`pagination.py` and `render.py` already knew how to paginate, and their tests
call the renderer directly. What was missing was `web.py` handing it the query
string: over HTTP, the link to page 2 always reloaded the first one. These tests
start the server and request the page the way the browser does.
"""

import base64
import re
import tempfile
import time
import unittest
import urllib.request

from litellm_rtksync import pagination
from litellm_rtksync.config import Settings
from litellm_rtksync.web import DashboardHandler, start_web

# More than one page and less than two: the second exists and is not full.
TOTAL = pagination.PER_PAGE + 2


class FakeClient:
    """Fake proxy with more keys than fit on one page."""

    def health(self):
        return True

    def list_keys(self):
        return [{"key_alias": f"chave-pag-{i:02d}", "rpm_limit": 60} for i in range(1, TOTAL + 1)]

    def list_teams(self):
        return []

    def list_models(self):
        return [{"model_name": "gpt-4o", "litellm_params": {"model": "openai/gpt-4o"}}]


class FakeEngine:
    def __init__(self, settings):
        self.settings = settings
        self.client = FakeClient()

    def sync_all(self):
        from litellm_rtksync.gateway import SyncEngine

        return SyncEngine(self.settings, client=self.client).sync_all()


class TestPaginationOverHttp(unittest.TestCase):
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
        recovery, _ = cls.settings.ensure_recovery_hash()
        cls.auth = base64.b64encode(f"admin:{recovery}".encode()).decode()
        cls.server = start_web(cls.settings, FakeEngine(cls.settings))
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"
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

    def _names(self, path: str) -> set:
        req = urllib.request.Request(self.base_url + path)
        req.add_header("Authorization", f"Basic {self.auth}")
        with urllib.request.urlopen(req, timeout=8) as resp:
            body = resp.read().decode("utf-8")
        return set(re.findall(r"chave-pag-\d\d", body))

    def test_the_second_page_shows_the_rows_the_first_one_does_not(self):
        first_page = self._names("/")
        second_page = self._names("/?page_keys=2")
        self.assertEqual(len(first_page), pagination.PER_PAGE)
        self.assertEqual(len(second_page), TOTAL - pagination.PER_PAGE)
        self.assertFalse(first_page & second_page, "a página 2 repetiu linhas da página 1")

    def test_the_page_of_another_grid_does_not_move_this_one(self):
        self.assertEqual(self._names("/?page_models=2"), self._names("/"))


if __name__ == "__main__":
    unittest.main()
