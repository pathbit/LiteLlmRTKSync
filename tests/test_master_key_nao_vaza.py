"""A master key não aparece em mensagem de erro, log ou histórico de ciclo.

Segredo montado de arquivo costuma chegar com um "\\n" no fim. O `http.client`
recusa o cabeçalho e escreve o valor inteiro na exceção
(`Invalid header value b'Bearer <a chave>\\n'`). Essa exceção era um erro
"inesperado" do ciclo: a mensagem ia para a linha `[FALHA] Ciclo interrompido`
do log e para o histórico que o painel mostra — com a master key dentro.

Duas barreiras, cada uma com o teste que a fixa:

- a partida recusa `LITELLM_MASTER_KEY` com quebra de linha, nomeando a
  variável e nunca o valor;
- o cliente, se ainda assim receber uma chave que não cabe num cabeçalho,
  devolve um `GatewayError` que diz o tipo do erro e nada do valor.
"""

from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from tempfile import TemporaryDirectory
from threading import Thread
import traceback
import unittest
from unittest.mock import patch

from litellm_rtksync.cli import main
from litellm_rtksync.config import Settings
from litellm_rtksync.gateway import GatewayClient, GatewayError, SyncEngine
from litellm_rtksync.logs import get_logger

SEGREDO = "sk-FALSA-0123456789abcdef"


class ProxyDeMentira(BaseHTTPRequestHandler):
    """Responde como um proxy saudável e vazio; anota o que recebeu."""

    recebidas = []

    def do_GET(self):
        type(self).recebidas.append(self.path)
        corpo = b'{"keys":[],"total_pages":1}' if self.path.startswith("/key/list") else b"[]"
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)

    def log_message(self, *_):
        pass


class TestClienteComChaveQueNaoCabeNoCabecalho(unittest.TestCase):
    """Sem `opener` injetado: é o `http.client` de verdade que recusa o cabeçalho."""

    def setUp(self):
        ProxyDeMentira.recebidas = []
        self.proxy = ThreadingHTTPServer(("127.0.0.1", 0), ProxyDeMentira)
        self.thread = Thread(target=self.proxy.serve_forever, kwargs={"poll_interval": 0.01})
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.proxy.server_port}"

    def tearDown(self):
        self.proxy.shutdown()
        self.thread.join()
        self.proxy.server_close()

    def test_the_error_names_the_variable_and_never_the_value(self):
        for chave in (SEGREDO + "\n", SEGREDO + "\r\n", "sk-\n" + SEGREDO, SEGREDO + "\u2014"):
            with self.subTest(chave=repr(chave)):
                cliente = GatewayClient(self.url, chave, timeout=5)
                with self.assertRaises(GatewayError) as ctx:
                    cliente.list_keys()
                mensagem = str(ctx.exception)
                self.assertIn("LITELLM_MASTER_KEY", mensagem)
                self.assertNotIn(SEGREDO, mensagem)
                # Nem pela exceção original: quem registrar o rastro não a vê.
                rastro = "".join(traceback.format_exception(ctx.exception))
                self.assertNotIn(SEGREDO, rastro)
                # Não houve resposta HTTP: o status fica vazio.
                self.assertIsNone(ctx.exception.status)

    def test_health_answers_no_instead_of_raising(self):
        self.assertFalse(GatewayClient(self.url, SEGREDO + "\n", timeout=5).health())

    def test_the_cycle_fails_without_the_key_in_the_log_or_in_the_summary(self):
        settings = Settings(litellm_url=self.url, master_key=SEGREDO + "\n", validate_credentials=False)
        with self.assertLogs(get_logger(), level="ERROR") as registro:
            resumo = SyncEngine(settings).sync_all()
        self.assertFalse(resumo["success"])
        self.assertNotIn(SEGREDO, json.dumps(resumo, ensure_ascii=False))
        self.assertNotIn(SEGREDO, "\n".join(registro.output))
        # É uma leitura que falhou com a causa dita, não um erro "inesperado".
        self.assertTrue(any("LITELLM_MASTER_KEY" in erro for erro in resumo["errors"]), resumo["errors"])
        self.assertNotIn("erro inesperado", "\n".join(registro.output))
        # Nenhuma requisição saiu com o cabeçalho quebrado.
        self.assertEqual(ProxyDeMentira.recebidas, [])


class TestPartidaComChaveComQuebraDeLinha(unittest.TestCase):
    def test_from_env_names_the_variable_and_never_the_value(self):
        for chave in (SEGREDO + "\n", SEGREDO + "\r\n", "a\nb" + SEGREDO):
            with self.subTest(chave=repr(chave)):
                with patch.dict(os.environ, {"LITELLM_MASTER_KEY": chave}, clear=True):
                    with self.assertRaises(ValueError) as ctx:
                        Settings.from_env()
                self.assertIn("LITELLM_MASTER_KEY", str(ctx.exception))
                self.assertNotIn(SEGREDO, str(ctx.exception))

    def test_a_key_without_a_line_break_is_read_as_it_came(self):
        for chave in (SEGREDO, " " + SEGREDO + " ", ""):
            with self.subTest(chave=repr(chave)):
                with patch.dict(os.environ, {"LITELLM_MASTER_KEY": chave}, clear=True):
                    self.assertEqual(Settings.from_env().master_key, chave)

    def test_the_command_line_refuses_to_start_in_every_mode(self):
        for modo in ((), ("--once",), ("--status",)):
            with self.subTest(modo=modo):
                saida, erro = io.StringIO(), io.StringIO()
                with TemporaryDirectory() as dados:
                    ambiente = {
                        "DATA_DIR": dados,
                        "LITELLM_URL": "http://127.0.0.1:9",
                        "LITELLM_MASTER_KEY": SEGREDO + "\n",
                    }
                    with patch.dict(os.environ, ambiente, clear=True), \
                            patch("sys.argv", ["litellmrtksync", *modo]), \
                            patch("litellm_rtksync.cli.rodar_daemon") as daemon, \
                            patch("litellm_rtksync.cli.SyncEngine") as motor:
                        with redirect_stdout(saida), redirect_stderr(erro), \
                                self.assertRaises(SystemExit) as resultado:
                            main()
                    daemon.assert_not_called()
                    motor.assert_not_called()
                    self.assertEqual(os.listdir(dados), [])
                self.assertEqual(resultado.exception.code, 2)
                self.assertIn("[ERRO] Configuração inválida: LITELLM_MASTER_KEY", erro.getvalue())
                self.assertNotIn(SEGREDO, saida.getvalue() + erro.getvalue())
                self.assertNotIn("Traceback", erro.getvalue())


if __name__ == "__main__":
    unittest.main()
