"""What the gateway said about each deployment reaches the right row, in the right words."""

import os
import re
import unittest

from litellm_rtksync.gateway import SEVERIDADE_INCOERENTE, SyncEngine, _classificar_erro_do_gateway, avaliar
from litellm_rtksync.config import Settings
from litellm_rtksync.logs import get_logger
from litellm_rtksync.models import RegisteredModelRecord, VirtualKeyRecord, group_connections
from litellm_rtksync.render import render_dashboard
from litellm_rtksync import web as web_server
from litellm_rtksync.gateway import log_msg

REPOSITORY = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Classification(unittest.TestCase):
    def state(self, error):
        return _classificar_erro_do_gateway(error)["state"]

    def test_a_port_or_an_address_is_not_a_status_code(self):
        self.assertEqual(self.state("litellm.APIConnectionError: cannot connect to host x:14010"), "unreachable")
        self.assertEqual(self.state("Cannot connect to host 10.0.0.1:4290 ssl:default"), "unknown")
        self.assertEqual(self.state("connection error <ssl.SSLContext object at 0x7f401a429c>"), "unreachable")

    def test_a_bare_status_code_still_counts(self):
        self.assertEqual(self.state("Error code: 401 - bad credential"), "invalid")
        self.assertEqual(self.state('{"error":{"code":429}}'), "rate_limited")

    def test_a_provider_answer_over_several_lines_keeps_its_reason(self):
        error = 'litellm.AuthenticationError: GeminiException - {\n  "error": {\n    "message": "API key not valid"\n'
        self.assertIn("API key not valid", _classificar_erro_do_gateway(error)["detail"])


def deployment(ident, name="same-name"):
    return {"model_name": name, "model_info": {"id": ident},
            "litellm_params": {"model": "groq/openai/gpt-oss-120b"}}


class VerdictPerDeployment(unittest.TestCase):
    def test_a_rejected_key_is_not_hidden_by_a_sibling_with_the_same_name(self):
        models = [RegisteredModelRecord(deployment("m1")), RegisteredModelRecord(deployment("m2"))]
        engine = SyncEngine(Settings(validate_credentials=True))
        engine._veredito_do_gateway = lambda _: {
            "m1": {"state": "invalid", "detail": "refused"},
            "m2": {"state": "valid", "detail": "accepted"},
        }
        summary = {"details": [], "invalid_credentials": 0}
        engine._verificar_modelos(models, summary)

        captured = {}
        handler = web_server.DashboardHandler.__new__(web_server.DashboardHandler)
        handler.engine = None
        handler.cron_scheduler = None
        handler.settings = None
        handler.probe_gateway = lambda: True
        previous = web_server.DashboardHandler.last_cycle
        web_server.DashboardHandler.last_cycle = summary
        self.addCleanup(setattr, web_server.DashboardHandler, "last_cycle", previous)
        captured = handler.collect_dashboard_state()["model_states"]
        self.assertEqual(captured, {"m1": "invalid", "m2": "valid"})

        page = render_dashboard(lang="en", models=models, connections=group_connections(models),
                                model_states=captured, gateway={"online": True})
        connections = page[page.index("detalhe-conexao-0") - 1500:page.index("detalhe-conexao-0")]
        self.assertIn("Rejected", connections)


class Counters(unittest.TestCase):
    def test_blocked_and_spent_keys_are_not_counted_as_expiring(self):
        class Proxy:
            def list_keys(self):
                return [{"key_alias": "a", "blocked": True}, {"key_alias": "b", "spend": 5, "max_budget": 1}]

            def list_teams(self):
                return []

            def list_models(self):
                return []

        summary = SyncEngine(Settings(validate_credentials=False), client=Proxy()).sync_all()
        self.assertEqual(summary["expiring"], 0)

    def test_after_a_failed_cycle_the_cards_count_what_the_tables_list(self):
        keys = [VirtualKeyRecord({"key_alias": "a"}), VirtualKeyRecord({"key_alias": "b"})]
        page = render_dashboard(lang="en", keys=keys, gateway={"online": True},
                                counters={"keys": 0, "teams": 0, "errors": ["keys: timeout"]})
        values = re.findall(r'<div class="metric-value [^"]*">([^<]*)</div>', page)
        self.assertEqual(values[:1], ["2"])


class PlatformCeiling(unittest.TestCase):
    def test_it_is_not_reported_as_enforced_and_a_team_is_called_a_team(self):
        findings = avaliar([], [{"team_id": "t", "team_alias": "roomy", "rpm_limit": 250}],
                           {"rpm_limit": 100}).por_severidade(SEVERIDADE_INCOERENTE)
        message = findings[0].mensagem
        # Portuguese in the log and in `--status`, like the rest of the report;
        # the page asks for its own language.
        self.assertIn("o time 'roomy'", message)
        self.assertIn("O gateway não o aplica", message)
        english = message.in_language("en")
        self.assertIn("team 'roomy'", english)
        self.assertIn("does not apply it", english)


class LogLines(unittest.TestCase):
    def test_the_level_is_written_once(self):
        with self.assertLogs(get_logger(), level="INFO") as logged:
            log_msg("INFO", "cycle started")
        self.assertEqual(logged.records[0].getMessage(), "cycle started")


class TestStack(unittest.TestCase):
    def test_the_panel_of_the_test_stack_reads_what_env_sets(self):
        with open(os.path.join(REPOSITORY, "docker-compose.test.yml"), encoding="utf-8") as handle:
            compose = handle.read()
        sidecar = compose[compose.index("\n  litellmrtk-sync:\n"):]
        for name in ("CREDENTIAL_CHECK_ENABLED", "PLATFORM_RPM_LIMIT", "OIDC_CLIENT_SECRET", "SSO_DISABLED"):
            self.assertIn(f"- {name}=${{{name}:-", sidecar)


if __name__ == "__main__":
    unittest.main()
