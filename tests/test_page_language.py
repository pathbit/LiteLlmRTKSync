"""What the engine says reaches the page in the page's language.

The offline card, the cycle log and the cron card showed the engine's Portuguese
sentences on the English and Spanish pages, and `--status` printed one English
sentence in the middle of its Portuguese report.
"""

import base64
import html
import io
import json
import os
import pathlib
import re
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import unquote_plus, urlsplit

from litellm_rtksync import web as web_server
from litellm_rtksync.cli import main
from litellm_rtksync.config import Settings
from litellm_rtksync.gateway import GatewayClient, SyncEngine
from litellm_rtksync.web import DashboardHandler, start_web
from litellm_rtksync.i18n import translate

PACKAGE = pathlib.Path(web_server.__file__).resolve().parent

# What only a Portuguese sentence has. Spanish shares some Portuguese words, so
# those are only listed for the English page.
NOT_SPANISH = r"[ãõç]|\bchave|recusad|\bERRO\b|provedor|orçamento|\bteto\b|inacess"
NOT_ENGLISH = NOT_SPANISH + r"|bloquead|\bvence\b|\bciclo\b|\bmodelos\b"


def refused_keys(lang):
    """The log line of a refused key listing, from the catalog."""
    return f"{translate('engine.read_keys', lang)}: /key/list: {translate('engine.master_key_refused', lang)}"


def above_team(lang):
    """The part of the finding that names the cap and the team, from the catalog."""
    template = translate("engine.above_team", lang)
    return template.split("{value}, ")[1].split(" —")[0].format(cap=60, team="squad")


class Answer(io.BytesIO):
    status = 200


class NotFollowed(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def proxy(routes, refused=False):
    """An opener for the client: the proxy's answers, without a network."""

    def send(request, timeout=None):
        path = urlsplit(request.full_url).path
        if refused and path != "/health/liveliness":
            raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, None)
        return Answer(json.dumps(routes.get(path, {})).encode())

    return send


def findings():
    """A proxy that gives the cycle one of everything it can report."""
    soon = (datetime.now(timezone.utc) + timedelta(seconds=120)).isoformat()
    keys = [
        {"key_alias": "above-team", "team_id": "t1", "rpm_limit": 600},
        {"key_alias": "closed", "rpm_limit": 0},
        {"key_alias": "old", "expires": "2020-01-01T00:00:00Z"},
        {"key_alias": "soon", "expires": soon},
        {"key_alias": "stopped", "blocked": True},
        {"key_alias": "spent", "max_budget": 1, "spend": 2},
    ]
    teams = [{"team_id": "t1", "team_alias": "squad", "rpm_limit": 60, "tpm_limit": 0}]
    models = [{"model_name": name, "model_info": {"id": name}, "litellm_params": {"model": "openai/x"}}
              for name in ("refused", "gone", "limited", "odd", "good", "silent")]
    health = {
        "healthy_endpoints": [{"model_id": "good"}],
        "unhealthy_endpoints": [
            {"model_id": "refused", "error": "AuthenticationError: bad key"},
            {"model_id": "gone", "error": "APIConnectionError: connection refused"},
            {"model_id": "limited", "error": "RateLimitError: slow down"},
            {"model_id": "odd", "error": ""},
        ],
    }
    return proxy({"/key/list": {"keys": keys}, "/team/list": teams, "/model/info": {"data": models},
                  "/health": health})


def visible_text(page):
    page = re.sub(r"<(script|style)\b.*?</\1>|<!--.*?-->", " ", page, flags=re.DOTALL)
    return html.unescape(re.sub(r"<[^>]+>", " ", page))


class PageLanguage(unittest.TestCase):
    def serve(self, opener, **settings_extra):
        web_server._gateway_probe_cache.clear()
        DashboardHandler.last_cycle = {}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        settings = Settings(litellm_url="http://proxy:4000", data_dir=tmp.name, web_host="127.0.0.1",
                            web_port=0, cron_enabled=False, **settings_extra)
        password, _ = settings.ensure_recovery_hash()
        self.auth = "Basic " + base64.b64encode(f"admin:{password}".encode()).decode()
        engine = SyncEngine(settings, client=GatewayClient("http://proxy:4000", "synthetic", opener=opener))
        self.server = start_web(settings, engine)
        self.addCleanup(self.stop_server)
        time.sleep(0.3)
        self.server.cron_scheduler.trigger_now()

    def stop_server(self):
        self.server.cron_scheduler.stop()
        self.server.shutdown()
        self.server.server_close()
        DashboardHandler.last_cycle = {}
        DashboardHandler.cron_scheduler = None
        web_server._gateway_probe_cache.clear()

    def page(self, lang):
        request = urllib.request.Request(f"http://127.0.0.1:{self.server.server_port}/?lang={lang}",
                                         headers={"Authorization": self.auth})
        with urllib.request.urlopen(request, timeout=8) as response:
            return visible_text(response.read().decode())

    def assertNoPortuguese(self, text, markers):
        lines = [line.strip() for line in text.splitlines() if re.search(markers, line)]
        self.assertEqual(lines, [])

    def test_the_offline_card_and_the_log_follow_the_language_of_the_page(self):
        self.serve(proxy({}, refused=True))
        for lang, markers in (("en", NOT_ENGLISH), ("es", NOT_SPANISH)):
            text = self.page(lang)
            self.assertIn(refused_keys(lang), text, lang)
            self.assertNoPortuguese(text, markers)
        self.assertIn(refused_keys("pt"), self.page("pt"))

    def test_the_message_after_run_now_follows_the_language(self):
        self.serve(proxy({}, refused=True))
        origin = f"http://127.0.0.1:{self.server.server_port}"
        request = urllib.request.Request(origin + "/actions/cron", data=b"", method="POST", headers={
            "Authorization": self.auth, "Origin": origin, "Sec-Fetch-Site": "same-origin",
            "Cookie": "rtksync_lang=en"})
        with self.assertRaises(urllib.error.HTTPError) as answer:
            urllib.request.build_opener(NotFollowed).open(request, timeout=8)
        answer.exception.close()
        self.assertIn("keys: /key/list: master key refused", unquote_plus(answer.exception.headers["Location"]))

    def test_findings_and_verdicts_follow_the_language_of_the_page(self):
        self.serve(findings(), platform_rpm_limit=50)
        english = self.page("en")
        for sentence in ("above the cap of 60 of team 'squad'", "above the platform ceiling of 50",
                         "declares 0", "expired and is still registered", "expires within the configured margin",
                         "blocked on the proxy", "budget exhausted", "key REFUSED by the provider",
                         "the gateway could not reach the provider", "the provider rate limited",
                         "without saying it is the credential", "no verdict from the gateway",
                         "the gateway called the provider and the key was accepted"):
            self.assertIn(sentence, english)
        self.assertNoPortuguese(english, NOT_ENGLISH)
        spanish = self.page("es")
        self.assertIn(above_team("es"), spanish)
        self.assertNoPortuguese(spanish, NOT_SPANISH)
        self.assertIn(above_team("pt"), self.page("pt"))

    def test_a_row_without_a_name_is_not_labelled_in_portuguese(self):
        self.serve(proxy({"/key/list": {"keys": [{"spend": 1}]}, "/team/list": [],
                          "/model/info": {"data": [{"model_name": "m", "litellm_params": {}}]}}))
        for lang in ("en", "es"):
            self.assertNotIn("(sem ", self.page(lang), lang)

    def test_every_engine_message_exists_in_the_three_languages(self):
        used = {key for source in PACKAGE.glob("*.py")
                for key in re.findall(r'"(engine\.[a-z_]+)"', source.read_text(encoding="utf-8"))}
        self.assertGreater(len(used), 30)
        for lang in ("en", "pt", "es"):
            catalog = json.loads((PACKAGE / "locales" / f"{lang}.json").read_text(encoding="utf-8"))
            self.assertEqual(sorted(used - set(catalog)), [], lang)

    def test_status_is_written_in_one_language(self):
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as data:
            env = {"DATA_DIR": data, "LITELLM_URL": "http://proxy:4000", "LITELLM_MASTER_KEY": "synthetic",
                   "PLATFORM_RPM_LIMIT": "50"}
            with patch.dict(os.environ, env, clear=True), patch("sys.argv", ["litellmrtksync", "--status"]), \
                    patch("litellm_rtksync.gateway._NO_REDIRECT_OPENER", findings()), \
                    redirect_stdout(output), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main()
        self.assertIn("team 'squad' declares 60, above the platform ceiling of 50", output.getvalue())
        self.assertNoPortuguese(output.getvalue(), NOT_ENGLISH)


if __name__ == "__main__":
    unittest.main()
