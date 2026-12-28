"""O ciclo sobrevive ao que ninguém previu, e a partida recusa o que não roda.

Três coisas, cada uma com o teste que a fixa:

- uma exceção que não é `GatewayError` dentro de um ciclo (payload malformado,
  tipo inesperado) é um ciclo que falhou — uma linha de log com o tipo — e não
  a morte da thread que conduz os ciclos;
- `SYNC_INTERVAL` zero, negativo ou que não é inteiro é erro de configuração na
  partida, com o nome da variável e o valor, em vez de um laço sem pausa sobre
  o proxy ou de um traceback;
- `--once` sai com 0 só quando chaves, times e modelos foram lidos sem erro
  fatal, e com 1 em todo o resto.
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


class ClienteQueExplode:
    """Devolve o que um proxy saudável devolveria, até a leitura combinada."""

    def __init__(self, explode_em="list_keys"):
        self.explode_em = explode_em

    def _ler(self, nome, valor):
        if nome == self.explode_em:
            raise TypeError("'NoneType' object is not\nsubscriptable")
        return valor

    def list_keys(self):
        return self._ler("list_keys", [{"key_alias": "a", "rpm_limit": 5}])

    def list_teams(self):
        return self._ler("list_teams", [])

    def list_models(self):
        return self._ler("list_models", [])


def motor_com(cliente):
    return SyncEngine(Settings(validate_credentials=False), client=cliente)


class TestExcecaoInesperadaNoCiclo(unittest.TestCase):
    def test_it_becomes_a_failed_cycle_with_one_log_line_naming_the_type(self):
        motor = motor_com(ClienteQueExplode())
        with self.assertLogs(get_logger(), level="ERROR") as registro:
            resumo = motor.sync_all()

        self.assertFalse(resumo["success"])
        self.assertEqual(len(resumo["errors"]), 1)
        self.assertIn("erro inesperado (TypeError)", resumo["errors"][0])
        # As contagens existem e valem zero: quem imprime o resumo não quebra.
        self.assertEqual((resumo["keys"], resumo["teams"], resumo["models"]), (0, 0, 0))
        self.assertEqual(resumo["details"], [])

        linhas = [linha for linha in registro.output if "erro inesperado" in linha]
        self.assertEqual(len(linhas), 1, registro.output)
        self.assertIn("(TypeError)", linhas[0])
        self.assertNotIn("\n", linhas[0])
        self.assertNotIn("Traceback", "".join(registro.output))

    def test_it_is_caught_wherever_in_the_cycle_it_happens(self):
        for leitura in ("list_keys", "list_teams", "list_models"):
            with self.subTest(leitura=leitura):
                with self.assertLogs(get_logger(), level="ERROR"):
                    resumo = motor_com(ClienteQueExplode(leitura)).sync_all()
                self.assertFalse(resumo["success"])

    def test_a_malformed_payload_from_the_proxy_does_not_escape_the_cycle(self):
        class Resposta(io.BytesIO):
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.close()
                return False

        # O cadastro de modelos que chega como lista, e não como objeto, dava o
        # ciclo inteiro por perdido (AttributeError na fronteira). Hoje custa só
        # a leitura dos modelos, relatada pelo nome da rota.
        def abrir(request, timeout=None):
            if "/key/list" in request.full_url:
                return Resposta(b'{"keys":[{"key_alias":"a"}],"total_pages":1}')
            return Resposta(b"[]" if "/team/list" in request.full_url else b"[1]")

        cliente = GatewayClient("http://proxy:4000", "sk-master-falsa", opener=abrir)
        with self.assertLogs(get_logger(), level="ERROR") as registro:
            resumo = motor_com(cliente).sync_all()
        self.assertFalse(resumo["success"])
        self.assertEqual(len(resumo["errors"]), 1, resumo["errors"])
        self.assertTrue(resumo["errors"][0].startswith("modelos: /model/info: resposta fora do formato"),
                        resumo["errors"])
        self.assertEqual(resumo["keys"], 1)
        self.assertFalse(any("erro inesperado" in linha for linha in registro.output))

    def test_a_model_or_credential_body_of_any_other_shape_is_a_failed_read_of_that_route(self):
        for corpo in ([1], "texto", 7, {"data": "nao-e-lista"}, {"data": 3}):
            with self.subTest(corpo=corpo):
                cliente = GatewayClient("http://proxy:4000", "sk-master-falsa")
                with patch.object(cliente, "_get", return_value=corpo):
                    with self.assertRaises(GatewayError) as erro:
                        cliente.list_models()
                self.assertIn("/model/info: resposta fora do formato", str(erro.exception))
        cliente = GatewayClient("http://proxy:4000", "sk-master-falsa")
        with patch.object(cliente, "_get", return_value=["x"]):
            with self.assertRaises(GatewayError) as erro:
                cliente.list_credentials()
        self.assertIn("/credentials: resposta fora do formato", str(erro.exception))
        # Vazio continua sendo "nenhum": é o que uma instalação nova devolve.
        for corpo in (None, {}, [], {"data": []}, {"data": None}):
            with self.subTest(vazio=corpo):
                with patch.object(cliente, "_get", return_value=corpo):
                    self.assertEqual(cliente.list_models(), [])

    def test_a_total_of_pages_that_is_not_a_number_costs_only_the_reading_of_the_keys(self):
        """Era um ciclo inteiro perdido: times e modelos nem chegavam a ser lidos."""
        class Resposta(io.BytesIO):
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.close()
                return False

        def abrir(request, timeout=None):
            if "/key/list" in request.full_url:
                return Resposta(b'{"keys":[{"key_alias":"a"}],"total_pages":"muitas"}')
            if "/team/list" in request.full_url:
                return Resposta(b'[{"team_id":"t1","team_alias":"um"}]')
            return Resposta(b'{"data":[{"model_name":"m1","litellm_params":{"model":"openai/m1"}}]}')

        cliente = GatewayClient("http://proxy:4000", "sk-master-falsa", opener=abrir)
        with self.assertLogs(get_logger(), level="ERROR"):
            resumo = motor_com(cliente).sync_all()
        self.assertFalse(resumo["success"])
        self.assertEqual(len(resumo["errors"]), 1)
        self.assertIn("chaves: /key/list: o proxy devolveu um total_pages que não é um número", resumo["errors"][0])
        self.assertNotIn("muitas", resumo["errors"][0])
        self.assertEqual((resumo["keys"], resumo["teams"], resumo["models"]), (0, 1, 1))

    def test_the_next_cycle_runs_normally(self):
        """A trava do motor é devolvida: um ciclo perdido não trava o seguinte."""
        cliente = ClienteQueExplode()
        motor = motor_com(cliente)
        with self.assertLogs(get_logger(), level="ERROR"):
            self.assertFalse(motor.sync_all()["success"])
        cliente.explode_em = None
        resumo = motor.sync_all()
        self.assertTrue(resumo["success"])
        self.assertEqual(resumo["keys"], 1)

    def test_the_scheduler_counts_it_as_a_failed_cycle(self):
        cron = CronScheduler(sync_callback=motor_com(ClienteQueExplode()).sync_all, interval_seconds=60)
        with self.assertLogs(get_logger(), level="ERROR"):
            entrada = cron.trigger_now()
        self.assertFalse(entrada["success"])
        self.assertIn("erro inesperado (TypeError)", entrada["error"])
        self.assertEqual(cron.get_status()["totalRuns"], 1)

    def test_a_callback_that_raises_is_logged_with_its_type(self):
        def ciclo_que_explode():
            raise KeyError("campo_que_faltou")

        cron = CronScheduler(sync_callback=ciclo_que_explode, interval_seconds=60)
        with self.assertLogs(get_logger(), level="ERROR") as registro:
            entrada = cron.trigger_now()
        self.assertFalse(entrada["success"])
        self.assertIn("KeyError", entrada["error"])
        linhas = [linha for linha in registro.output if "erro inesperado" in linha]
        self.assertEqual(len(linhas), 1, registro.output)
        self.assertIn("KeyError", linhas[0])

    def test_the_scheduler_thread_stays_alive_after_the_surprise(self):
        cron = CronScheduler(sync_callback=motor_com(ClienteQueExplode()).sync_all, interval_seconds=60)
        cron.start()
        try:
            limite = time.monotonic() + 5
            while cron.get_status()["totalRuns"] < 1 and time.monotonic() < limite:
                time.sleep(0.01)
            estado = cron.get_status()
            self.assertEqual(estado["totalRuns"], 1)
            self.assertFalse(estado["lastResult"]["success"])
            self.assertTrue(cron._thread.is_alive(), "a thread do agendador morreu com o ciclo")
            self.assertTrue(estado["active"])
        finally:
            cron.stop()


class TestIntervaloInvalidoNaPartida(unittest.TestCase):
    def test_from_env_names_the_variable_and_the_value(self):
        for valor in ("0", "-5", "abc", "1.5", ""):
            with self.subTest(valor=valor):
                with patch.dict(os.environ, {"SYNC_INTERVAL": valor}, clear=True):
                    with self.assertRaises(ValueError) as ctx:
                        Settings.from_env()
                self.assertIn("SYNC_INTERVAL", str(ctx.exception))
                self.assertIn(repr(valor), str(ctx.exception))

    def test_a_valid_interval_is_read_as_before(self):
        for valor, esperado in (("60", 60), (" 45 ", 45)):
            with self.subTest(valor=valor):
                with patch.dict(os.environ, {"SYNC_INTERVAL": valor}, clear=True):
                    self.assertEqual(Settings.from_env().sync_interval, esperado)
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(Settings.from_env().sync_interval, 300)

    def rodar(self, ambiente, *argumentos):
        saida, erro = io.StringIO(), io.StringIO()
        with TemporaryDirectory() as dados:
            ambiente = dict(ambiente, DATA_DIR=dados, LITELLM_URL="http://127.0.0.1:9")
            with patch.dict(os.environ, ambiente, clear=True), \
                    patch("sys.argv", ["litellmrtksync", *argumentos]), \
                    patch("litellm_rtksync.cli.rodar_daemon") as daemon, \
                    patch("litellm_rtksync.cli.SyncEngine") as motor:
                with redirect_stdout(saida), redirect_stderr(erro), \
                        self.assertRaises(SystemExit) as resultado:
                    main()
            # Nada começou: nem laço, nem ciclo, nem arquivo no diretório de dados.
            daemon.assert_not_called()
            motor.assert_not_called()
            self.assertEqual(os.listdir(dados), [])
        return resultado.exception.code, saida.getvalue(), erro.getvalue()

    def test_the_command_line_refuses_to_start_instead_of_looping_or_crashing(self):
        for valor in ("0", "-5", "abc"):
            for modo in ((), ("--once",), ("--status",)):
                with self.subTest(valor=valor, modo=modo):
                    codigo, saida, erro = self.rodar({"SYNC_INTERVAL": valor}, *modo)
                    self.assertEqual(codigo, 2)
                    self.assertEqual(saida, "")
                    self.assertIn("[ERRO] Configuração inválida: SYNC_INTERVAL=", erro)
                    self.assertIn(repr(valor), erro)
                    self.assertNotIn("Traceback", erro)

    def test_the_interval_flag_is_held_to_the_same_rule(self):
        for valor in ("0", "-5"):
            with self.subTest(valor=valor):
                codigo, _, erro = self.rodar({}, "--interval", valor)
                self.assertEqual(codigo, 2)
                self.assertIn("--interval", erro)
                self.assertIn("maior que zero", erro)
                self.assertNotIn("Traceback", erro)


class TestSaidaDoOnce(unittest.TestCase):
    """`--once`: 0 só com chaves, times e modelos lidos sem erro fatal."""

    BOAS = {
        "/health/liveliness": (200, b'"I\'m alive!"'),
        "/key/list": (200, b'{"keys":[{"key_alias":"a","rpm_limit":5}],"total_pages":1}'),
        "/team/list": (200, b"[]"),
        "/model/info": (200, b'{"data":[]}'),
        "/health": (200, b'{"healthy_endpoints":[],"unhealthy_endpoints":[]}'),
    }

    def setUp(self):
        logs.reset_logging()
        self.addCleanup(logs.reset_logging)

    def rodar_once(self, **trocas):
        respostas = dict(self.BOAS, **{f"/{k.replace('_', '/')}": v for k, v in trocas.items()})

        class Tratador(BaseHTTPRequestHandler):
            def do_GET(self):
                status, corpo = respostas.get(urlsplit(self.path).path, (404, b"{}"))
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)

            def log_message(self, *_):
                pass

        saida, erro = io.StringIO(), io.StringIO()
        with TemporaryDirectory() as dados, ThreadingHTTPServer(("127.0.0.1", 0), Tratador) as proxy:
            thread = Thread(target=proxy.serve_forever, kwargs={"poll_interval": 0.01})
            thread.start()
            try:
                ambiente = {
                    "DATA_DIR": dados,
                    "LITELLM_URL": f"http://127.0.0.1:{proxy.server_port}",
                    "LITELLM_MASTER_KEY": "sk-master-falsa",
                }
                with patch.dict(os.environ, ambiente, clear=True), \
                        patch("sys.argv", ["litellmrtksync", "--once"]):
                    with redirect_stdout(saida), redirect_stderr(erro), \
                            self.assertRaises(SystemExit) as resultado:
                        main()
            finally:
                proxy.shutdown()
                thread.join()
                logs.reset_logging()
        return resultado.exception.code, saida.getvalue() + erro.getvalue()

    def test_zero_when_the_three_reads_work(self):
        codigo, texto = self.rodar_once()
        self.assertEqual(codigo, 0, texto)
        self.assertIn("Ciclo concluído: 1 chave(s)", texto)

    def test_zero_when_the_proxy_simply_has_no_model_route(self):
        """`/model/info` 404 é tolerado de propósito: instalação sem modelos."""
        codigo, texto = self.rodar_once(model_info=(404, b'{"detail":"Not Found"}'))
        self.assertEqual(codigo, 0, texto)

    def test_one_when_a_single_read_is_lost(self):
        for rota, resposta in (
            ("key_list", (500, b'{"error":"db"}')),
            ("team_list", (500, b'{"error":"db"}')),
            ("model_info", (401, b'{"error":"auth"}')),
        ):
            with self.subTest(rota=rota):
                codigo, texto = self.rodar_once(**{rota: resposta})
                self.assertEqual(codigo, 1, texto)
                self.assertNotIn("Traceback", texto)

    def test_one_and_no_traceback_when_the_payload_is_malformed(self):
        codigo, texto = self.rodar_once(model_info=(200, json.dumps([1]).encode()))
        self.assertEqual(codigo, 1, texto)
        self.assertIn("/model/info: resposta fora do formato", texto)
        self.assertNotIn("erro inesperado", texto)
        self.assertNotIn("Traceback", texto)

    def test_one_and_no_traceback_when_a_read_raises_what_nobody_foresaw(self):
        with patch.object(GatewayClient, "list_models", side_effect=AttributeError("surpresa")):
            codigo, texto = self.rodar_once()
        self.assertEqual(codigo, 1, texto)
        self.assertIn("erro inesperado (AttributeError)", texto)
        self.assertNotIn("Traceback", texto)


if __name__ == "__main__":
    unittest.main()
