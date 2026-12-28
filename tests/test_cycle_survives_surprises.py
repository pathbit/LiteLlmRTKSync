"""The cycle survives what nobody expected, and startup refuses what cannot run.

Three things, each with the test that pins it down:

- an exception that is not `GatewayError` inside a cycle (malformed payload,
  unexpected type) is a cycle that failed — one log line with the type — and not
  the death of the thread that drives the cycles;
- a `SYNC_INTERVAL` that is zero, negative or not an integer is a configuration
  error at startup, with the variable name and the value, instead of a loop with
  no pause hammering the proxy or a traceback;
- `--once` exits with 0 only when keys, teams and models were read without a
  fatal error, and with 1 in everything else.
"""

from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from tempfile import TemporaryDirectory
from threading import Thread
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from litellm_rtksync import logs
from litellm_rtksync.cli import main
from litellm_rtksync.config import Settings
from litellm_rtksync.cron import CronScheduler
from litellm_rtksync.gateway import GatewayClient, GatewayError, SyncEngine
from litellm_rtksync.logs import get_logger


class ExplodingClient:
    """Returns what a healthy proxy would return, up to the agreed read."""

    def __init__(self, explodes_on="list_keys"):
        self.explodes_on = explodes_on

    def _read(self, name, value):
        if name == self.explodes_on:
            raise TypeError("'NoneType' object is not\nsubscriptable")
        return value

    def list_keys(self):
        return self._read("list_keys", [{"key_alias": "a", "rpm_limit": 5}])

    def list_teams(self):
        return self._read("list_teams", [])

    def list_models(self):
        return self._read("list_models", [])


def engine_with(client):
    return SyncEngine(Settings(validate_credentials=False), client=client)


class TestUnexpectedCycleException(unittest.TestCase):
    def test_it_becomes_a_failed_cycle_with_one_log_line_naming_the_type(self):
        engine = engine_with(ExplodingClient())
        with self.assertLogs(get_logger(), level="ERROR") as record:
            digest = engine.sync_all()

        self.assertFalse(digest["success"])
        self.assertEqual(len(digest["errors"]), 1)
        self.assertIn("erro inesperado (TypeError)", digest["errors"][0])
        # The counts exist and are zero: whoever prints the summary does not break.
        self.assertEqual((digest["keys"], digest["teams"], digest["models"]), (0, 0, 0))
        self.assertEqual(digest["details"], [])

        lines = [line for line in record.output if "erro inesperado" in line]
        self.assertEqual(len(lines), 1, record.output)
        self.assertIn("(TypeError)", lines[0])
        self.assertNotIn("\n", lines[0])
        self.assertNotIn("Traceback", "".join(record.output))

    def test_it_is_caught_wherever_in_the_cycle_it_happens(self):
        for reader in ("list_keys", "list_teams", "list_models"):
            with self.subTest(reader=reader):
                with self.assertLogs(get_logger(), level="ERROR"):
                    digest = engine_with(ExplodingClient(reader)).sync_all()
                self.assertFalse(digest["success"])

    def test_a_malformed_payload_from_the_proxy_does_not_escape_the_cycle(self):
        class FakeHttpResponse(io.BytesIO):
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.close()
                return False

        # A model registry that arrived as a list, not as an object, used to lose the
        # whole cycle (AttributeError at the boundary). Today it only costs the model
        # read, reported by the route name.
        def open_url(request, timeout=None):
            if "/key/list" in request.full_url:
                return FakeHttpResponse(b'{"keys":[{"key_alias":"a"}],"total_pages":1}')
            return FakeHttpResponse(b"[]" if "/team/list" in request.full_url else b"[1]")

        client = GatewayClient("http://proxy:4000", "sk-master-falsa", opener=open_url)
        with self.assertLogs(get_logger(), level="ERROR") as record:
            digest = engine_with(client).sync_all()
        self.assertFalse(digest["success"])
        self.assertEqual(len(digest["errors"]), 1, digest["errors"])
        self.assertTrue(digest["errors"][0].startswith("modelos: /model/info: resposta fora do formato"),
                        digest["errors"])
        self.assertEqual(digest["keys"], 1)
        self.assertFalse(any("erro inesperado" in line for line in record.output))

    def test_a_model_or_credential_body_of_any_other_shape_is_a_failed_read_of_that_route(self):
        for body in ([1], "texto", 7, {"data": "nao-e-lista"}, {"data": 3}):
            with self.subTest(body=body):
                client = GatewayClient("http://proxy:4000", "sk-master-falsa")
                with patch.object(client, "_get", return_value=body):
                    with self.assertRaises(GatewayError) as error:
                        client.list_models()
                self.assertIn("/model/info: resposta fora do formato", str(error.exception))
        client = GatewayClient("http://proxy:4000", "sk-master-falsa")
        with patch.object(client, "_get", return_value=["x"]):
            with self.assertRaises(GatewayError) as error:
                client.list_credentials()
        self.assertIn("/credentials: resposta fora do formato", str(error.exception))
        # Empty still means "none": it is what a new install returns.
        for body in (None, {}, [], {"data": []}, {"data": None}):
            with self.subTest(empty=body):
                with patch.object(client, "_get", return_value=body):
                    self.assertEqual(client.list_models(), [])

    def test_a_total_of_pages_that_is_not_a_number_costs_only_the_reading_of_the_keys(self):
        """It was a whole cycle lost: teams and models were never even read."""
        class FakeHttpResponse(io.BytesIO):
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.close()
                return False

        def open_url(request, timeout=None):
            if "/key/list" in request.full_url:
                return FakeHttpResponse(b'{"keys":[{"key_alias":"a"}],"total_pages":"muitas"}')
            if "/team/list" in request.full_url:
                return FakeHttpResponse(b'[{"team_id":"t1","team_alias":"um"}]')
            return FakeHttpResponse(b'{"data":[{"model_name":"m1","litellm_params":{"model":"openai/m1"}}]}')

        client = GatewayClient("http://proxy:4000", "sk-master-falsa", opener=open_url)
        with self.assertLogs(get_logger(), level="ERROR"):
            digest = engine_with(client).sync_all()
        self.assertFalse(digest["success"])
        self.assertEqual(len(digest["errors"]), 1)
        self.assertIn("chaves: /key/list: o proxy devolveu um total_pages que não é um número", digest["errors"][0])
        self.assertNotIn("muitas", digest["errors"][0])
        self.assertEqual((digest["keys"], digest["teams"], digest["models"]), (0, 1, 1))

    def test_the_next_cycle_runs_normally(self):
        """The engine lock is released: a lost cycle does not block the next one."""
        client = ExplodingClient()
        engine = engine_with(client)
        with self.assertLogs(get_logger(), level="ERROR"):
            self.assertFalse(engine.sync_all()["success"])
        client.explodes_on = None
        digest = engine.sync_all()
        self.assertTrue(digest["success"])
        self.assertEqual(digest["keys"], 1)

    def test_the_scheduler_counts_it_as_a_failed_cycle(self):
        cron = CronScheduler(sync_callback=engine_with(ExplodingClient()).sync_all, interval_seconds=60)
        with self.assertLogs(get_logger(), level="ERROR"):
            entry = cron.trigger_now()
        self.assertFalse(entry["success"])
        self.assertIn("erro inesperado (TypeError)", entry["error"])
        self.assertEqual(cron.get_status()["totalRuns"], 1)

    def test_a_callback_that_raises_is_logged_with_its_type(self):
        def exploding_cycle():
            raise KeyError("campo_que_faltou")

        cron = CronScheduler(sync_callback=exploding_cycle, interval_seconds=60)
        with self.assertLogs(get_logger(), level="ERROR") as record:
            entry = cron.trigger_now()
        self.assertFalse(entry["success"])
        self.assertIn("KeyError", entry["error"])
        lines = [line for line in record.output if "erro inesperado" in line]
        self.assertEqual(len(lines), 1, record.output)
        self.assertIn("KeyError", lines[0])

    def test_the_scheduler_thread_stays_alive_after_the_surprise(self):
        cron = CronScheduler(sync_callback=engine_with(ExplodingClient()).sync_all, interval_seconds=60)
        cron.start()
        try:
            deadline = time.monotonic() + 5
            while cron.get_status()["totalRuns"] < 1 and time.monotonic() < deadline:
                time.sleep(0.01)
            state = cron.get_status()
            self.assertEqual(state["totalRuns"], 1)
            self.assertFalse(state["lastResult"]["success"])
            self.assertTrue(cron._thread.is_alive(), "a thread do agendador morreu com o ciclo")
            self.assertTrue(state["active"])
        finally:
            cron.stop()


class TestInvalidIntervalAtStartup(unittest.TestCase):
    def test_from_env_names_the_variable_and_the_value(self):
        for value in ("0", "-5", "abc", "1.5", ""):
            with self.subTest(value=value):
                with patch.dict(os.environ, {"SYNC_INTERVAL": value}, clear=True):
                    with self.assertRaises(ValueError) as ctx:
                        Settings.from_env()
                self.assertIn("SYNC_INTERVAL", str(ctx.exception))
                self.assertIn(repr(value), str(ctx.exception))

    def test_a_valid_interval_is_read_as_before(self):
        for value, expected_value in (("60", 60), (" 45 ", 45)):
            with self.subTest(value=value):
                with patch.dict(os.environ, {"SYNC_INTERVAL": value}, clear=True):
                    self.assertEqual(Settings.from_env().sync_interval, expected_value)
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(Settings.from_env().sync_interval, 300)

    def run_case(self, env, *args_list):
        output, error = io.StringIO(), io.StringIO()
        with TemporaryDirectory() as data:
            env = dict(env, DATA_DIR=data, LITELLM_URL="http://127.0.0.1:9")
            with patch.dict(os.environ, env, clear=True), \
                    patch("sys.argv", ["litellmrtksync", *args_list]), \
                    patch("litellm_rtksync.cli.run_daemon") as daemon, \
                    patch("litellm_rtksync.cli.SyncEngine") as engine:
                with redirect_stdout(output), redirect_stderr(error), \
                        self.assertRaises(SystemExit) as result:
                    main()
            # Nothing started: no loop, no cycle, no file in the data directory.
            daemon.assert_not_called()
            engine.assert_not_called()
            self.assertEqual(os.listdir(data), [])
        return result.exception.code, output.getvalue(), error.getvalue()

    def test_the_command_line_refuses_to_start_instead_of_looping_or_crashing(self):
        for value in ("0", "-5", "abc"):
            for mode in ((), ("--once",), ("--status",)):
                with self.subTest(value=value, mode=mode):
                    code, output, error = self.run_case({"SYNC_INTERVAL": value}, *mode)
                    self.assertEqual(code, 2)
                    self.assertEqual(output, "")
                    self.assertIn("[ERROR] Configuração inválida: SYNC_INTERVAL=", error)
                    self.assertIn(repr(value), error)
                    self.assertNotIn("Traceback", error)

    def test_the_interval_flag_is_held_to_the_same_rule(self):
        for value in ("0", "-5"):
            with self.subTest(value=value):
                code, _, error = self.run_case({}, "--interval", value)
                self.assertEqual(code, 2)
                self.assertIn("--interval", error)
                self.assertIn("maior que zero", error)
                self.assertNotIn("Traceback", error)


class TestOnceExitStatus(unittest.TestCase):
    """`--once`: 0 only with keys, teams and models read without a fatal error."""

    GOOD_RESPONSES = {
        "/health/liveliness": (200, b'"I\'m alive!"'),
        "/key/list": (200, b'{"keys":[{"key_alias":"a","rpm_limit":5}],"total_pages":1}'),
        "/team/list": (200, b"[]"),
        "/model/info": (200, b'{"data":[]}'),
        "/health": (200, b'{"healthy_endpoints":[],"unhealthy_endpoints":[]}'),
    }

    def setUp(self):
        logs.reset_logging()
        self.addCleanup(logs.reset_logging)

    def run_once(self, **overrides):
        responses = dict(self.GOOD_RESPONSES, **{f"/{k.replace('_', '/')}": v for k, v in overrides.items()})

        class FakeProxyHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                status, body = responses.get(urlsplit(self.path).path, (404, b"{}"))
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        output, error = io.StringIO(), io.StringIO()
        with TemporaryDirectory() as data, ThreadingHTTPServer(("127.0.0.1", 0), FakeProxyHandler) as proxy:
            thread = Thread(target=proxy.serve_forever, kwargs={"poll_interval": 0.01})
            thread.start()
            try:
                env = {
                    "DATA_DIR": data,
                    "LITELLM_URL": f"http://127.0.0.1:{proxy.server_port}",
                    "LITELLM_MASTER_KEY": "sk-master-falsa",
                }
                with patch.dict(os.environ, env, clear=True), \
                        patch("sys.argv", ["litellmrtksync", "--once"]):
                    with redirect_stdout(output), redirect_stderr(error), \
                            self.assertRaises(SystemExit) as result:
                        main()
            finally:
                proxy.shutdown()
                thread.join()
                logs.reset_logging()
        return result.exception.code, output.getvalue() + error.getvalue()

    def test_zero_when_the_three_reads_work(self):
        code, text = self.run_once()
        self.assertEqual(code, 0, text)
        self.assertIn("Ciclo concluído: 1 chave(s)", text)

    def test_zero_when_the_proxy_simply_has_no_model_route(self):
        """`/model/info` 404 is tolerated on purpose: an install with no models."""
        code, text = self.run_once(model_info=(404, b'{"detail":"Not Found"}'))
        self.assertEqual(code, 0, text)

    def test_one_when_a_single_read_is_lost(self):
        for route, response in (
            ("key_list", (500, b'{"error":"db"}')),
            ("team_list", (500, b'{"error":"db"}')),
            ("model_info", (401, b'{"error":"auth"}')),
        ):
            with self.subTest(route=route):
                code, text = self.run_once(**{route: response})
                self.assertEqual(code, 1, text)
                self.assertNotIn("Traceback", text)

    def test_one_and_no_traceback_when_the_payload_is_malformed(self):
        code, text = self.run_once(model_info=(200, json.dumps([1]).encode()))
        self.assertEqual(code, 1, text)
        self.assertIn("/model/info: resposta fora do formato", text)
        self.assertNotIn("erro inesperado", text)
        self.assertNotIn("Traceback", text)

    def test_one_and_no_traceback_when_a_read_raises_what_nobody_foresaw(self):
        with patch.object(GatewayClient, "list_models", side_effect=AttributeError("surpresa")):
            code, text = self.run_once()
        self.assertEqual(code, 1, text)
        self.assertIn("erro inesperado (AttributeError)", text)
        self.assertNotIn("Traceback", text)


if __name__ == "__main__":
    unittest.main()
