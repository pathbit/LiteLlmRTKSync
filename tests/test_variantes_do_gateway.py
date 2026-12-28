"""Cada variante de implantação do gateway, com as respostas MEDIDAS nela.

O sincronizador só fala com a API administrativa do proxy. Há implantações em
que o endereço responde HTTP e essa API não está lá, e antes disto todas elas
terminavam em uma de duas mentiras: "proxy inacessível" (quando o servidor
respondia 501 ou 404) ou "zero chaves, tudo certo" (quando respondia 200 com
qualquer coisa).

As tabelas abaixo repetem os status e os corpos medidos contra as imagens
reais — proxy Python e rust-first (tudo 200), componente `gateway` de uma
implantação dividida (404 nas rotas administrativas, liveliness 200), gateway
Rust sozinho (501 em tudo, liveliness inclusive), litellm-rs (404 nas rotas
administrativas), servidor que devolve 200 vazio ou JSON genérico, e master key
errada (401).

Dois caminhos são exercitados com a mesma tabela: o cliente, com um `opener`
falso e sem rede; e a linha de comando, contra um servidor HTTP no loopback,
como `test_cli_status.py` já faz.
"""

from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch
import urllib.error
from urllib.parse import urlsplit

from litellm_rtksync import logs
from litellm_rtksync.cli import main
from litellm_rtksync.config import Settings
from litellm_rtksync.gateway import GatewayClient, GatewayError, SyncEngine
from litellm_rtksync.i18n import translate

VIVO = b'"I\'m alive!"'
NAO_ENCONTRADO = b'{"detail":"Not Found"}'
NAO_IMPLEMENTADO = (
    b'{"error":{"message":"the gateway does not serve this route",'
    b'"type":"not_implemented","code":"route"}}'
)
CHAVE_RECUSADA = (
    b'{"error":{"message":"Authentication Error, Invalid API key provided.",'
    b'"type":"token_not_found_in_db","param":"key","code":"401"}}'
)

# Cada variante: caminho -> (status, corpo). "*" responde por todo o resto.
PROXY_PYTHON = {
    "/health/liveliness": (200, VIVO),
    "/key/list": (200, json.dumps({
        "keys": [{"key_alias": "chave-ok", "team_id": "t1", "rpm_limit": 5}],
        "total_count": 1, "current_page": 1, "total_pages": 1,
    }).encode()),
    "/team/list": (200, json.dumps(
        [{"team_id": "t1", "team_alias": "time-apertado", "rpm_limit": 10}]
    ).encode()),
    "/model/info": (200, json.dumps({"data": [
        {"model_name": "fake-bom", "litellm_params": {"model": "openai/fake-model"},
         "model_info": {"id": "m1"}},
    ]}).encode()),
    "/health": (200, b'{"healthy_endpoints":[],"unhealthy_endpoints":[]}'),
    "/router/settings": (200, b'{"fields":[],"current_values":{}}'),
    "*": (404, NAO_ENCONTRADO),
}
COMPONENTE_GATEWAY = {
    "/health/liveliness": (200, VIVO),
    "/health": (200, b'{"healthy_endpoints":[],"unhealthy_endpoints":[]}'),
    "*": (404, NAO_ENCONTRADO),
}
RUST_SOZINHO = {"*": (501, NAO_IMPLEMENTADO)}
LITELLM_RS = {
    "/health": (200, b'{"success":true,"data":{"status":"alive","version":"0.11.1"}}'),
    "*": (404, b""),
}
DUZENTOS_VAZIO = {"*": (200, b"")}
JSON_GENERICO = {"*": (200, b'{"status":"ok"}')}
MASTER_KEY_ERRADA = {
    "/health/liveliness": (200, VIVO),
    "*": (401, CHAVE_RECUSADA),
}


def resposta_de(variante, caminho):
    return variante.get(caminho) or variante["*"]


class RespostaFalsa(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
        return False


def opener_de(variante):
    """Um `opener` que responde como a variante, sem rede."""

    def abrir(request, timeout=None):
        status, corpo = resposta_de(variante, urlsplit(request.full_url).path)
        if status >= 400:
            # O cliente não lê o corpo de um erro; o corpo medido viaja de
            # verdade no caminho da linha de comando, pelo servidor no loopback.
            raise urllib.error.HTTPError(request.full_url, status, "erro", {}, None)
        return RespostaFalsa(corpo)

    return abrir


def cliente_de(variante):
    return GatewayClient("http://proxy:4000", "sk-master-falsa", opener=opener_de(variante))


class TestClienteEmCadaVariante(unittest.TestCase):
    def assert_sem_api_administrativa(self, variante, status):
        cliente = cliente_de(variante)
        for leitura, rota in ((cliente.list_keys, "/key/list"), (cliente.list_teams, "/team/list")):
            with self.subTest(rota=rota):
                with self.assertRaises(GatewayError) as ctx:
                    leitura()
                mensagem = str(ctx.exception)
                self.assertEqual(ctx.exception.status, status)
                self.assertIn(rota, mensagem)
                self.assertIn(f"HTTP {status}", mensagem)
                self.assertIn("não expõe a API administrativa", mensagem)
                self.assertIn("LITELLM_URL", mensagem)
                self.assertIn("backend (porta 4001)", mensagem)
                self.assertIn("litellm-gateway", mensagem)
                self.assertIn("não são suportados", mensagem)
                # O servidor respondeu: "inacessível" mandaria olhar a rede.
                self.assertNotIn("inacessível", mensagem)
        self.assertFalse(cliente.health())
        return cliente

    def assert_sem_formato(self, variante):
        cliente = cliente_de(variante)
        for leitura, rota in ((cliente.list_keys, "/key/list"), (cliente.list_teams, "/team/list")):
            with self.subTest(rota=rota):
                with self.assertRaises(GatewayError) as ctx:
                    leitura()
                mensagem = str(ctx.exception)
                self.assertIn(rota, mensagem)
                self.assertIn("sem o formato da API administrativa", mensagem)
                self.assertIn("LITELLM_URL", mensagem)
                self.assertNotIn("inacessível", mensagem)
        self.assertFalse(cliente.health())

    def test_the_python_proxy_envelope_works(self):
        cliente = cliente_de(PROXY_PYTHON)
        self.assertTrue(cliente.health())
        self.assertEqual([k["key_alias"] for k in cliente.list_keys()], ["chave-ok"])
        self.assertEqual([t["team_alias"] for t in cliente.list_teams()], ["time-apertado"])
        self.assertEqual([m["model_name"] for m in cliente.list_models()], ["fake-bom"])
        self.assertTrue(cliente.health())

    def test_an_installation_without_keys_or_teams_is_a_normal_state(self):
        vazia = dict(PROXY_PYTHON)
        vazia["/key/list"] = (200, b'{"keys":[],"total_count":0,"current_page":1,"total_pages":0}')
        vazia["/team/list"] = (200, b"[]")
        cliente = cliente_de(vazia)
        self.assertEqual(cliente.list_keys(), [])
        self.assertEqual(cliente.list_teams(), [])
        self.assertTrue(cliente.health())

    def test_teams_inside_an_object_are_accepted_too(self):
        variante = dict(PROXY_PYTHON)
        variante["/team/list"] = (200, b'{"teams":[{"team_id":"t1"}],"total":1}')
        self.assertEqual(cliente_de(variante).list_teams(), [{"team_id": "t1"}])

    def test_the_gateway_component_of_a_split_deployment_is_named_as_such(self):
        cliente = self.assert_sem_api_administrativa(COMPONENTE_GATEWAY, 404)
        # As rotas tolerantes continuam tolerantes.
        self.assertEqual(cliente.list_models(), [])
        self.assertEqual(cliente.router_settings(), {})

    def test_a_standalone_rust_gateway_answers_and_is_not_called_unreachable(self):
        self.assert_sem_api_administrativa(RUST_SOZINHO, 501)

    def test_litellm_rs_is_a_different_product_and_is_named_as_such(self):
        self.assert_sem_api_administrativa(LITELLM_RS, 404)

    def test_an_empty_200_is_not_an_installation_with_zero_keys(self):
        self.assert_sem_formato(DUZENTOS_VAZIO)

    def test_generic_json_is_not_the_administrative_api(self):
        self.assert_sem_formato(JSON_GENERICO)

    def test_a_wrong_master_key_turns_health_false(self):
        cliente = cliente_de(MASTER_KEY_ERRADA)
        # Antes de qualquer leitura administrativa só o liveliness responde, e
        # ele é público: 200 mesmo com a chave errada.
        self.assertTrue(cliente.health())
        with self.assertRaises(GatewayError) as ctx:
            cliente.list_keys()
        self.assertEqual(ctx.exception.status, 401)
        self.assertIn("master key recusada", str(ctx.exception))
        self.assertNotIn("sk-master-falsa", str(ctx.exception))
        self.assertFalse(cliente.health())

    def test_a_non_json_answer_on_an_administrative_route_turns_health_false(self):
        pagina = {"/health/liveliness": (200, VIVO), "*": (200, b"<html>login</html>")}
        cliente = cliente_de(pagina)
        with self.assertRaises(GatewayError) as ctx:
            cliente.list_keys()
        self.assertIn("não é JSON", str(ctx.exception))
        self.assertEqual(ctx.exception.status, 200)
        self.assertFalse(cliente.health())

    def test_a_web_page_answer_says_the_address_is_probably_wrong(self):
        pagina = {"/health/liveliness": (200, VIVO), "*": (200, b"<!DOCTYPE html><html></html>")}
        cliente = cliente_de(pagina)
        for read in (cliente.list_keys, cliente.list_teams, cliente.list_models):
            with self.subTest(read=read.__name__):
                with self.assertRaises(GatewayError) as ctx:
                    read()
                self.assertIn("LITELLM_URL", str(ctx.exception))
        for lang in ("pt", "en", "es"):
            with self.subTest(lang=lang):
                self.assertIn(
                    "LITELLM_URL",
                    translate("engine.not_json", lang, path="/key/list", error="x"),
                )


class TestSaudeSegueAUltimaLeituraAdministrativa(unittest.TestCase):
    def test_health_comes_back_after_a_successful_administrative_read(self):
        variante = dict(MASTER_KEY_ERRADA)
        cliente = cliente_de(variante)
        with self.assertRaises(GatewayError):
            cliente.list_keys()
        with self.assertRaises(GatewayError):
            cliente.list_teams()
        self.assertFalse(cliente.health())

        # A chave foi corrigida: cada rota volta quando a leitura DELA dá certo.
        variante.update(PROXY_PYTHON)
        cliente.list_keys()
        self.assertFalse(cliente.health(), "/team/list ainda não foi relida")
        cliente.list_teams()
        self.assertTrue(cliente.health())

    def test_one_refused_route_is_enough_even_if_the_other_answers(self):
        variante = dict(PROXY_PYTHON)
        variante["/key/list"] = (401, CHAVE_RECUSADA)
        cliente = cliente_de(variante)
        with self.assertRaises(GatewayError):
            cliente.list_keys()
        cliente.list_teams()
        self.assertFalse(cliente.health())

    def test_a_server_error_on_the_administrative_route_leaves_health_to_liveliness(self):
        """500 é o proxy certo em dificuldade; quem responde por ele é o liveliness."""
        variante = dict(PROXY_PYTHON)
        variante["/key/list"] = (500, b'{"error":"db"}')
        cliente = cliente_de(variante)
        with self.assertRaises(GatewayError):
            cliente.list_keys()
        self.assertTrue(cliente.health())

    def test_a_connection_failure_is_still_reported_as_unreachable(self):
        def abrir(request, timeout=None):
            raise urllib.error.URLError("conexao recusada")

        cliente = GatewayClient("http://proxy:4000", "sk-master-falsa", opener=abrir)
        with self.assertRaises(GatewayError) as ctx:
            cliente.list_keys()
        self.assertIsNone(ctx.exception.status)
        self.assertIn("inacessível", str(ctx.exception))
        self.assertFalse(cliente.health())

    def test_a_failed_liveliness_still_means_unhealthy(self):
        variante = dict(PROXY_PYTHON)
        variante["/health/liveliness"] = (503, b"")
        cliente = cliente_de(variante)
        cliente.list_keys()
        cliente.list_teams()
        self.assertFalse(cliente.health())


class TestCicloEmCadaVariante(unittest.TestCase):
    """O ciclo falha em vez de relatar zero chaves com tudo verde."""

    def ciclo(self, variante):
        settings = Settings(litellm_url="http://proxy:4000", master_key="sk-master-falsa")
        motor = SyncEngine(settings, client=cliente_de(variante))
        return motor, motor.sync_all()

    def test_the_python_proxy_cycle_succeeds(self):
        motor, resumo = self.ciclo(PROXY_PYTHON)
        self.assertTrue(resumo["success"], resumo["errors"])
        self.assertEqual((resumo["keys"], resumo["teams"], resumo["models"]), (1, 1, 1))
        self.assertTrue(motor.client.health())

    def test_every_other_variant_fails_the_cycle_and_turns_health_false(self):
        for nome, variante in (
            ("componente gateway", COMPONENTE_GATEWAY),
            ("rust sozinho", RUST_SOZINHO),
            ("litellm-rs", LITELLM_RS),
            ("200 vazio", DUZENTOS_VAZIO),
            ("json generico", JSON_GENERICO),
            ("master key errada", MASTER_KEY_ERRADA),
        ):
            with self.subTest(variante=nome):
                motor, resumo = self.ciclo(variante)
                self.assertFalse(resumo["success"])
                self.assertTrue(any(e.startswith("chaves: /key/list") for e in resumo["errors"]),
                                resumo["errors"])
                self.assertTrue(any(e.startswith("times: /team/list") for e in resumo["errors"]),
                                resumo["errors"])
                self.assertFalse(motor.client.health())


class TestLinhaDeComandoEmCadaVariante(unittest.TestCase):
    """`--status` sai com 2 e `--once` com 1 quando a API administrativa falha."""

    def setUp(self):
        # O `--once` configura o log no DATA_DIR do teste; sem isto o logger de
        # um teste vazaria para o seguinte.
        logs.reset_logging()
        self.addCleanup(logs.reset_logging)

    def rodar(self, variante, comando):
        class Tratador(BaseHTTPRequestHandler):
            def do_GET(self):
                status, corpo = resposta_de(variante, urlsplit(self.path).path)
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
                        patch("sys.argv", ["litellmrtksync", comando]):
                    with redirect_stdout(saida), redirect_stderr(erro), \
                            self.assertRaises(SystemExit) as resultado:
                        main()
            finally:
                proxy.shutdown()
                thread.join()
                logs.reset_logging()
        return resultado.exception.code, saida.getvalue(), erro.getvalue()

    def test_status_and_once_pass_on_the_python_proxy(self):
        codigo, saida, erro = self.rodar(PROXY_PYTHON, "--status")
        self.assertEqual((codigo, erro), (0, ""))
        self.assertIn("chave-ok", saida)
        codigo, saida, _ = self.rodar(PROXY_PYTHON, "--once")
        self.assertEqual(codigo, 0, saida)

    def test_status_names_the_missing_administrative_api(self):
        for nome, variante, status in (
            ("componente gateway", COMPONENTE_GATEWAY, 404),
            ("rust sozinho", RUST_SOZINHO, 501),
            ("litellm-rs", LITELLM_RS, 404),
        ):
            with self.subTest(variante=nome):
                codigo, saida, erro = self.rodar(variante, "--status")
                self.assertEqual(codigo, 2)
                self.assertEqual(saida, "")
                self.assertIn(f"HTTP {status}", erro)
                self.assertIn("não expõe a API administrativa", erro)
                self.assertNotIn("inacessível", erro)
                self.assertNotIn("Traceback", erro)
                self.assertNotIn("sk-master-falsa", erro)

    def test_status_refuses_an_answer_without_the_administrative_format(self):
        for nome, variante in (("200 vazio", DUZENTOS_VAZIO), ("json generico", JSON_GENERICO)):
            with self.subTest(variante=nome):
                codigo, saida, erro = self.rodar(variante, "--status")
                self.assertEqual(codigo, 2)
                self.assertEqual(saida, "")
                self.assertIn("sem o formato da API administrativa", erro)
                self.assertNotIn("Traceback", erro)

    def test_status_reports_a_wrong_master_key(self):
        codigo, saida, erro = self.rodar(MASTER_KEY_ERRADA, "--status")
        self.assertEqual(codigo, 2)
        self.assertEqual(saida, "")
        self.assertIn("master key recusada", erro)
        self.assertNotIn("sk-master-falsa", erro)

    def test_once_exits_one_on_every_failing_variant(self):
        for nome, variante, trecho in (
            ("componente gateway", COMPONENTE_GATEWAY, "não expõe a API administrativa"),
            ("rust sozinho", RUST_SOZINHO, "não expõe a API administrativa"),
            ("litellm-rs", LITELLM_RS, "não expõe a API administrativa"),
            ("200 vazio", DUZENTOS_VAZIO, "sem o formato da API administrativa"),
            ("json generico", JSON_GENERICO, "sem o formato da API administrativa"),
            ("master key errada", MASTER_KEY_ERRADA, "master key recusada"),
        ):
            with self.subTest(variante=nome):
                codigo, saida, erro = self.rodar(variante, "--once")
                self.assertEqual(codigo, 1, saida)
                self.assertIn(trecho, saida)
                self.assertNotIn("Traceback", saida + erro)
                self.assertNotIn("sk-master-falsa", saida + erro)


if __name__ == "__main__":
    unittest.main()
