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

ALIVE_BODY = b'"I\'m alive!"'
NOT_FOUND = b'{"detail":"Not Found"}'
NOT_IMPLEMENTED = (
    b'{"error":{"message":"the gateway does not serve this route",'
    b'"type":"not_implemented","code":"route"}}'
)
KEY_REFUSED = (
    b'{"error":{"message":"Authentication Error, Invalid API key provided.",'
    b'"type":"token_not_found_in_db","param":"key","code":"401"}}'
)

# Cada variante: caminho -> (status, corpo). "*" responde por todo o resto.
PROXY_PYTHON = {
    "/health/liveliness": (200, ALIVE_BODY),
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
    "*": (404, NOT_FOUND),
}
GATEWAY_COMPONENT = {
    "/health/liveliness": (200, ALIVE_BODY),
    "/health": (200, b'{"healthy_endpoints":[],"unhealthy_endpoints":[]}'),
    "*": (404, NOT_FOUND),
}
RUST_ONLY = {"*": (501, NOT_IMPLEMENTED)}
LITELLM_RS = {
    "/health": (200, b'{"success":true,"data":{"status":"alive","version":"0.11.1"}}'),
    "*": (404, b""),
}
EMPTY_200 = {"*": (200, b"")}
GENERIC_JSON = {"*": (200, b'{"status":"ok"}')}
WRONG_MASTER_KEY = {
    "/health/liveliness": (200, ALIVE_BODY),
    "*": (401, KEY_REFUSED),
}


def response_from(variant, path):
    return variant.get(path) or variant["*"]


class FakeResponse(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
        return False


def opener_for(variant):
    """Um `opener` que responde como a variante, sem rede."""

    def open_url(request, timeout=None):
        status, body = response_from(variant, urlsplit(request.full_url).path)
        if status >= 400:
            # O cliente não lê o corpo de um erro; o corpo medido viaja de
            # verdade no caminho da linha de comando, pelo servidor no loopback.
            raise urllib.error.HTTPError(request.full_url, status, "erro", {}, None)
        return FakeResponse(body)

    return open_url


def client_for(variant):
    return GatewayClient("http://proxy:4000", "sk-master-falsa", opener=opener_for(variant))


class TestClientPerVariant(unittest.TestCase):
    def assert_no_admin_api(self, variant, status):
        client = client_for(variant)
        for reader, route in ((client.list_keys, "/key/list"), (client.list_teams, "/team/list")):
            with self.subTest(route=route):
                with self.assertRaises(GatewayError) as ctx:
                    reader()
                message = str(ctx.exception)
                self.assertEqual(ctx.exception.status, status)
                self.assertIn(route, message)
                self.assertIn(f"HTTP {status}", message)
                self.assertIn("não expõe a API administrativa", message)
                self.assertIn("LITELLM_URL", message)
                self.assertIn("backend (porta 4001)", message)
                self.assertIn("litellm-gateway", message)
                self.assertIn("não são suportados", message)
                # O servidor respondeu: "inacessível" mandaria olhar a rede.
                self.assertNotIn("inacessível", message)
        self.assertFalse(client.health())
        return client

    def assert_wrong_shape(self, variant):
        client = client_for(variant)
        for reader, route in ((client.list_keys, "/key/list"), (client.list_teams, "/team/list")):
            with self.subTest(route=route):
                with self.assertRaises(GatewayError) as ctx:
                    reader()
                message = str(ctx.exception)
                self.assertIn(route, message)
                self.assertIn("sem o formato da API administrativa", message)
                self.assertIn("LITELLM_URL", message)
                self.assertNotIn("inacessível", message)
        self.assertFalse(client.health())

    def test_the_python_proxy_envelope_works(self):
        client = client_for(PROXY_PYTHON)
        self.assertTrue(client.health())
        self.assertEqual([k["key_alias"] for k in client.list_keys()], ["chave-ok"])
        self.assertEqual([t["team_alias"] for t in client.list_teams()], ["time-apertado"])
        self.assertEqual([m["model_name"] for m in client.list_models()], ["fake-bom"])
        self.assertTrue(client.health())

    def test_an_installation_without_keys_or_teams_is_a_normal_state(self):
        empty_db = dict(PROXY_PYTHON)
        empty_db["/key/list"] = (200, b'{"keys":[],"total_count":0,"current_page":1,"total_pages":0}')
        empty_db["/team/list"] = (200, b"[]")
        client = client_for(empty_db)
        self.assertEqual(client.list_keys(), [])
        self.assertEqual(client.list_teams(), [])
        self.assertTrue(client.health())

    def test_teams_inside_an_object_are_accepted_too(self):
        variant = dict(PROXY_PYTHON)
        variant["/team/list"] = (200, b'{"teams":[{"team_id":"t1"}],"total":1}')
        self.assertEqual(client_for(variant).list_teams(), [{"team_id": "t1"}])

    def test_the_gateway_component_of_a_split_deployment_is_named_as_such(self):
        client = self.assert_no_admin_api(GATEWAY_COMPONENT, 404)
        # As rotas tolerantes continuam tolerantes.
        self.assertEqual(client.list_models(), [])
        self.assertEqual(client.router_settings(), {})

    def test_a_standalone_rust_gateway_answers_and_is_not_called_unreachable(self):
        self.assert_no_admin_api(RUST_ONLY, 501)

    def test_litellm_rs_is_a_different_product_and_is_named_as_such(self):
        self.assert_no_admin_api(LITELLM_RS, 404)

    def test_an_empty_200_is_not_an_installation_with_zero_keys(self):
        self.assert_wrong_shape(EMPTY_200)

    def test_generic_json_is_not_the_administrative_api(self):
        self.assert_wrong_shape(GENERIC_JSON)

    def test_a_wrong_master_key_turns_health_false(self):
        client = client_for(WRONG_MASTER_KEY)
        # Antes de qualquer leitura administrativa só o liveliness responde, e
        # ele é público: 200 mesmo com a chave errada.
        self.assertTrue(client.health())
        with self.assertRaises(GatewayError) as ctx:
            client.list_keys()
        self.assertEqual(ctx.exception.status, 401)
        self.assertIn("master key recusada", str(ctx.exception))
        self.assertNotIn("sk-master-falsa", str(ctx.exception))
        self.assertFalse(client.health())

    def test_a_non_json_answer_on_an_administrative_route_turns_health_false(self):
        page = {"/health/liveliness": (200, ALIVE_BODY), "*": (200, b"<html>login</html>")}
        client = client_for(page)
        with self.assertRaises(GatewayError) as ctx:
            client.list_keys()
        self.assertIn("não é JSON", str(ctx.exception))
        self.assertEqual(ctx.exception.status, 200)
        self.assertFalse(client.health())

    def test_a_web_page_answer_says_the_address_is_probably_wrong(self):
        page = {"/health/liveliness": (200, ALIVE_BODY), "*": (200, b"<!DOCTYPE html><html></html>")}
        client = client_for(page)
        for read in (client.list_keys, client.list_teams, client.list_models):
            with self.subTest(read=read.__name__):
                with self.assertRaises(GatewayError) as ctx:
                    read()
                self.assertIn("LITELLM_URL", str(ctx.exception))
                # A placeholder nobody fills leaves the whole text unformatted.
                self.assertNotIn("{", str(ctx.exception))
        for lang in ("pt", "en", "es"):
            with self.subTest(lang=lang):
                text = translate("engine.not_json", lang, path="/key/list", error="x")
                self.assertIn("LITELLM_URL", text)
                self.assertNotIn("{", text)


class TestHealthFollowsLastAdminRead(unittest.TestCase):
    def test_health_comes_back_after_a_successful_administrative_read(self):
        variant = dict(WRONG_MASTER_KEY)
        client = client_for(variant)
        with self.assertRaises(GatewayError):
            client.list_keys()
        with self.assertRaises(GatewayError):
            client.list_teams()
        self.assertFalse(client.health())

        # A chave foi corrigida: cada rota volta quando a leitura DELA dá certo.
        variant.update(PROXY_PYTHON)
        client.list_keys()
        self.assertFalse(client.health(), "/team/list ainda não foi relida")
        client.list_teams()
        self.assertTrue(client.health())

    def test_one_refused_route_is_enough_even_if_the_other_answers(self):
        variant = dict(PROXY_PYTHON)
        variant["/key/list"] = (401, KEY_REFUSED)
        client = client_for(variant)
        with self.assertRaises(GatewayError):
            client.list_keys()
        client.list_teams()
        self.assertFalse(client.health())

    def test_a_server_error_on_the_administrative_route_leaves_health_to_liveliness(self):
        """500 é o proxy certo em dificuldade; quem responde por ele é o liveliness."""
        variant = dict(PROXY_PYTHON)
        variant["/key/list"] = (500, b'{"error":"db"}')
        client = client_for(variant)
        with self.assertRaises(GatewayError):
            client.list_keys()
        self.assertTrue(client.health())

    def test_a_connection_failure_is_still_reported_as_unreachable(self):
        def open_url(request, timeout=None):
            raise urllib.error.URLError("conexao recusada")

        client = GatewayClient("http://proxy:4000", "sk-master-falsa", opener=open_url)
        with self.assertRaises(GatewayError) as ctx:
            client.list_keys()
        self.assertIsNone(ctx.exception.status)
        self.assertIn("inacessível", str(ctx.exception))
        self.assertFalse(client.health())

    def test_a_failed_liveliness_still_means_unhealthy(self):
        variant = dict(PROXY_PYTHON)
        variant["/health/liveliness"] = (503, b"")
        client = client_for(variant)
        client.list_keys()
        client.list_teams()
        self.assertFalse(client.health())


class TestCyclePerVariant(unittest.TestCase):
    """O ciclo falha em vez de relatar zero chaves com tudo verde."""

    def cycle(self, variant):
        settings = Settings(litellm_url="http://proxy:4000", master_key="sk-master-falsa")
        engine = SyncEngine(settings, client=client_for(variant))
        return engine, engine.sync_all()

    def test_the_python_proxy_cycle_succeeds(self):
        engine, digest = self.cycle(PROXY_PYTHON)
        self.assertTrue(digest["success"], digest["errors"])
        self.assertEqual((digest["keys"], digest["teams"], digest["models"]), (1, 1, 1))
        self.assertTrue(engine.client.health())

    def test_every_other_variant_fails_the_cycle_and_turns_health_false(self):
        for name, variant in (
            ("componente gateway", GATEWAY_COMPONENT),
            ("rust sozinho", RUST_ONLY),
            ("litellm-rs", LITELLM_RS),
            ("200 vazio", EMPTY_200),
            ("json generico", GENERIC_JSON),
            ("master key errada", WRONG_MASTER_KEY),
        ):
            with self.subTest(variant=name):
                engine, digest = self.cycle(variant)
                self.assertFalse(digest["success"])
                self.assertTrue(any(e.startswith("chaves: /key/list") for e in digest["errors"]),
                                digest["errors"])
                self.assertTrue(any(e.startswith("times: /team/list") for e in digest["errors"]),
                                digest["errors"])
                self.assertFalse(engine.client.health())


class TestCliPerVariant(unittest.TestCase):
    """`--status` sai com 2 e `--once` com 1 quando a API administrativa falha."""

    def setUp(self):
        # O `--once` configura o log no DATA_DIR do teste; sem isto o logger de
        # um teste vazaria para o seguinte.
        logs.reset_logging()
        self.addCleanup(logs.reset_logging)

    def run_case(self, variant, command):
        class FakeProxyHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                status, body = response_from(variant, urlsplit(self.path).path)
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
                        patch("sys.argv", ["litellmrtksync", command]):
                    with redirect_stdout(output), redirect_stderr(error), \
                            self.assertRaises(SystemExit) as result:
                        main()
            finally:
                proxy.shutdown()
                thread.join()
                logs.reset_logging()
        return result.exception.code, output.getvalue(), error.getvalue()

    def test_status_and_once_pass_on_the_python_proxy(self):
        code, output, error = self.run_case(PROXY_PYTHON, "--status")
        self.assertEqual((code, error), (0, ""))
        self.assertIn("chave-ok", output)
        code, output, _ = self.run_case(PROXY_PYTHON, "--once")
        self.assertEqual(code, 0, output)

    def test_status_names_the_missing_administrative_api(self):
        for name, variant, status in (
            ("componente gateway", GATEWAY_COMPONENT, 404),
            ("rust sozinho", RUST_ONLY, 501),
            ("litellm-rs", LITELLM_RS, 404),
        ):
            with self.subTest(variant=name):
                code, output, error = self.run_case(variant, "--status")
                self.assertEqual(code, 2)
                self.assertEqual(output, "")
                self.assertIn(f"HTTP {status}", error)
                self.assertIn("não expõe a API administrativa", error)
                self.assertNotIn("inacessível", error)
                self.assertNotIn("Traceback", error)
                self.assertNotIn("sk-master-falsa", error)

    def test_status_refuses_an_answer_without_the_administrative_format(self):
        for name, variant in (("200 vazio", EMPTY_200), ("json generico", GENERIC_JSON)):
            with self.subTest(variant=name):
                code, output, error = self.run_case(variant, "--status")
                self.assertEqual(code, 2)
                self.assertEqual(output, "")
                self.assertIn("sem o formato da API administrativa", error)
                self.assertNotIn("Traceback", error)

    def test_status_reports_a_wrong_master_key(self):
        code, output, error = self.run_case(WRONG_MASTER_KEY, "--status")
        self.assertEqual(code, 2)
        self.assertEqual(output, "")
        self.assertIn("master key recusada", error)
        self.assertNotIn("sk-master-falsa", error)

    def test_once_exits_one_on_every_failing_variant(self):
        for name, variant, snippet in (
            ("componente gateway", GATEWAY_COMPONENT, "não expõe a API administrativa"),
            ("rust sozinho", RUST_ONLY, "não expõe a API administrativa"),
            ("litellm-rs", LITELLM_RS, "não expõe a API administrativa"),
            ("200 vazio", EMPTY_200, "sem o formato da API administrativa"),
            ("json generico", GENERIC_JSON, "sem o formato da API administrativa"),
            ("master key errada", WRONG_MASTER_KEY, "master key recusada"),
        ):
            with self.subTest(variant=name):
                code, output, error = self.run_case(variant, "--once")
                self.assertEqual(code, 1, output)
                self.assertIn(snippet, output)
                self.assertNotIn("Traceback", output + error)
                self.assertNotIn("sk-master-falsa", output + error)


if __name__ == "__main__":
    unittest.main()
