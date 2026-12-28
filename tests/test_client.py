"""Cliente da API administrativa: paginação, erros e o que ele nunca faz.

Sem rede: cada teste injeta um `opener` que devolve a resposta combinada. O que
importa aqui é o comportamento nas bordas — página parcial, rota ausente numa
versão antiga, master key recusada, proxy fora do ar — porque é onde um cliente
mal escrito perde dado em silêncio.
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from threading import Thread
import unittest
import urllib.error

from litellm_rtksync.gateway import GatewayClient, GatewayError


class RespostaFalsa(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
        return False


def opener_de(mapa, registro=None):
    """Devolve um opener que responde conforme o caminho pedido."""

    def abrir(request, timeout=None):
        caminho = request.full_url.split("://", 1)[1].split("/", 1)[1]
        caminho = "/" + caminho
        if registro is not None:
            registro.append((request.full_url, dict(request.header_items())))
        for prefixo, resposta in mapa.items():
            if caminho.startswith(prefixo.lstrip("/")) or caminho.startswith(prefixo):
                if isinstance(resposta, int):
                    raise urllib.error.HTTPError(request.full_url, resposta, "erro", {}, None)
                return RespostaFalsa(json.dumps(resposta).encode())
        raise urllib.error.HTTPError(request.full_url, 404, "nao encontrado", {}, None)

    return abrir


class TestPaginacao(unittest.TestCase):
    def test_every_page_is_collected_not_only_the_first(self):
        paginas = {
            1: {"keys": [{"key_alias": "a"}, {"key_alias": "b"}], "total_pages": 2},
            2: {"keys": [{"key_alias": "c"}], "total_pages": 2},
        }

        def abrir(request, timeout=None):
            numero = int(request.full_url.split("page=")[1].split("&")[0])
            return RespostaFalsa(json.dumps(paginas[numero]).encode())

        cliente = GatewayClient("http://proxy:4000", "mk", opener=abrir)
        chaves = cliente.list_keys()
        self.assertEqual([k["key_alias"] for k in chaves], ["a", "b", "c"])

    def test_a_list_that_never_ends_stops_at_the_page_cap(self):
        """Total de páginas absurdo e páginas sempre cheias: a caminhada tem fim."""
        from litellm_rtksync import gateway

        pedidas = []

        def abrir(request, timeout=None):
            pedidas.append(request.full_url)
            if "/key/list" not in request.full_url:
                return RespostaFalsa(b"{}")
            chave = {"key_alias": f"a{len(pedidas)}"}
            return RespostaFalsa(json.dumps({"keys": [chave], "total_pages": 10 ** 30}).encode())

        teto = gateway.LIMITE_DE_PAGINAS
        gateway.LIMITE_DE_PAGINAS = 3
        self.addCleanup(setattr, gateway, "LIMITE_DE_PAGINAS", teto)
        cliente = GatewayClient("http://proxy:4000", "mk", opener=abrir)
        with self.assertRaises(GatewayError) as ctx:
            cliente.list_keys()
        self.assertEqual(len(pedidas), 3)
        self.assertIn("a leitura foi interrompida", str(ctx.exception))
        self.assertEqual(ctx.exception.status, 200)
        self.assertGreaterEqual(teto, 10_000)
        # O liveliness responde, e mesmo assim a leitura das chaves não se completa.
        self.assertFalse(cliente.health())

    def test_the_same_page_twice_ends_the_walk(self):
        """Proxy que não atende o parâmetro `page`: 10.000 pedidos e as mesmas chaves 10.000 vezes."""
        pedidas = []

        def abrir(request, timeout=None):
            if "/key/list" not in request.full_url:
                return RespostaFalsa(b"{}")
            pedidas.append(request.full_url)
            return RespostaFalsa(json.dumps({"keys": [{"key_alias": "a"}, {"key_alias": "b"}], "total_pages": 9}).encode())

        cliente = GatewayClient("http://proxy:4000", "mk", opener=abrir)
        with self.assertRaises(GatewayError) as ctx:
            cliente.list_keys()
        self.assertEqual(len(pedidas), 2)
        self.assertIn("as mesmas chaves da página anterior", str(ctx.exception))
        self.assertEqual(ctx.exception.status, 200)
        self.assertFalse(cliente.health())

    def test_a_total_of_pages_that_is_not_a_number_is_an_answer_out_of_format(self):
        """`int()` do valor levantava ValueError, OverflowError ou TypeError: o ciclo inteiro caía, e o --status com ele."""
        for total in ("abc", "3.0", float("inf"), float("nan"), [3], {"n": 3}):
            with self.subTest(total=str(total)):
                def abrir(request, timeout=None, total=total):
                    if "/key/list" not in request.full_url:
                        return RespostaFalsa(b"{}")
                    return RespostaFalsa(json.dumps({"keys": [{"key_alias": "a"}], "total_pages": total}).encode())

                cliente = GatewayClient("http://proxy:4000", "mk", opener=abrir)
                with self.assertRaises(GatewayError) as ctx:
                    cliente.list_keys()
                self.assertIn(f"total_pages que não é um número de páginas ({type(total).__name__})", str(ctx.exception))
                self.assertEqual(ctx.exception.status, 200)
                self.assertFalse(cliente.health())

    def test_a_total_of_pages_in_another_readable_form_is_still_walked(self):
        for total, esperadas in (("3", 3), (2.0, 2), (None, 1), (0, 1), (-4, 1), (True, 1)):
            with self.subTest(total=total):
                pedidas = []

                def abrir(request, timeout=None, total=total, pedidas=pedidas):
                    pedidas.append(request.full_url)
                    chave = {"key_alias": f"a{len(pedidas)}"}
                    return RespostaFalsa(json.dumps({"keys": [chave], "total_pages": total}).encode())

                chaves = GatewayClient("http://proxy:4000", "mk", opener=abrir).list_keys()
                self.assertEqual(len(pedidas), esperadas)
                self.assertEqual(len(chaves), esperadas)

    def test_an_empty_page_ends_the_walk(self):
        cliente = GatewayClient("http://proxy:4000", "mk",
                                opener=opener_de({"/key/list": {"keys": [], "total_pages": 9}}))
        self.assertEqual(cliente.list_keys(), [])

    def test_string_entries_are_dropped_instead_of_crashing(self):
        """Sem return_full_object a API devolve strings; nao sao chaves utilizaveis."""
        cliente = GatewayClient(
            "http://proxy:4000", "mk",
            opener=opener_de({"/key/list": {"keys": ["sk-abc", {"key_alias": "a"}], "total_pages": 1}}),
        )
        self.assertEqual(cliente.list_keys(), [{"key_alias": "a"}])

    def test_a_page_of_identifiers_only_is_not_an_installation_with_zero_keys(self):
        """O proxy tem chaves e não atendeu `return_full_object`: é falha de leitura, não "zero chaves"."""
        cliente = GatewayClient(
            "http://proxy:4000", "mk",
            opener=opener_de({
                "/key/list": {"keys": ["hash-falso-um", "hash-falso-dois"], "total_pages": 1},
                "/health/liveliness": "I'm alive!",
            }),
        )
        with self.assertRaises(GatewayError) as ctx:
            cliente.list_keys()
        mensagem = str(ctx.exception)
        self.assertIn("2 chave(s) só como identificador", mensagem)
        self.assertIn("return_full_object", mensagem)
        # O identificador de uma chave não é texto de log.
        self.assertNotIn("hash-falso", mensagem)
        self.assertEqual(ctx.exception.status, 200)
        # Como toda resposta 200 que não serve a leitura, desmente o `health()`.
        self.assertFalse(cliente.health())


class TestErros(unittest.TestCase):
    def test_a_rejected_master_key_says_so(self):
        cliente = GatewayClient("http://proxy:4000", "errada", opener=opener_de({"/key/list": 401}))
        with self.assertRaises(GatewayError) as ctx:
            cliente.list_keys()
        self.assertIn("master key", str(ctx.exception))
        self.assertEqual(ctx.exception.status, 401)

    def test_an_unreachable_proxy_is_reported_as_such(self):
        def abrir(request, timeout=None):
            raise urllib.error.URLError("conexao recusada")

        cliente = GatewayClient("http://proxy:4000", "mk", opener=abrir)
        with self.assertRaises(GatewayError) as ctx:
            cliente.list_keys()
        self.assertIn("inacessível", str(ctx.exception))

    def test_health_answers_false_instead_of_raising(self):
        def abrir(request, timeout=None):
            raise urllib.error.URLError("fora do ar")

        self.assertFalse(GatewayClient("http://proxy:4000", opener=abrir).health())

    def test_something_on_the_port_that_does_not_speak_http_is_an_unreachable_proxy(self):
        """Outro serviço na porta, ou resposta cortada no meio: é falha de acesso, não exceção solta."""
        import http.client

        for erro in (http.client.BadStatusLine("SSH-2.0-OpenSSH\x1b[31m"), http.client.IncompleteRead(b"{", 10)):
            with self.subTest(erro=type(erro).__name__):
                def abrir(request, timeout=None, erro=erro):
                    raise erro

                cliente = GatewayClient("http://proxy:4000", "mk", opener=abrir)
                self.assertFalse(cliente.health())
                with self.assertRaises(GatewayError) as ctx:
                    cliente.list_keys()
                mensagem = str(ctx.exception)
                self.assertIn(f"resposta que não é HTTP: {type(erro).__name__}", mensagem)
                self.assertIsNone(ctx.exception.status)
                # O texto do erro é o que o outro lado mandou: não vai para o log.
                self.assertNotIn("SSH-2.0", mensagem)
                self.assertNotIn("\x1b", mensagem)

    def test_an_address_the_http_client_refuses_is_a_request_that_could_not_be_built(self):
        """Nada atendeu: dizer "resposta que não é HTTP" mandava olhar o proxy, e o erro está em LITELLM_URL."""
        for endereco, tipo in (("http://127.0.0.1:9/pro xy", "InvalidURL"), ("http://[::1", "ValueError")):
            with self.subTest(endereco=endereco):
                cliente = GatewayClient(endereco, "mk")
                self.assertFalse(cliente.health())
                with self.assertRaises(GatewayError) as ctx:
                    cliente.list_keys()
                mensagem = str(ctx.exception)
                self.assertIn(f"a requisição não pôde ser montada ({tipo})", mensagem)
                self.assertIn("LITELLM_URL", mensagem)
                self.assertNotIn("resposta que não é HTTP", mensagem)
                self.assertIsNone(ctx.exception.status)

    def test_an_older_version_without_the_credentials_route_returns_empty(self):
        """404 em /credentials significa versao anterior a tabela, nao falha."""
        cliente = GatewayClient("http://proxy:4000", "mk", opener=opener_de({"/credentials": 404}))
        self.assertEqual(cliente.list_credentials(), [])

    def test_a_non_json_body_is_reported_clearly(self):
        def abrir(request, timeout=None):
            return RespostaFalsa(b"<html>gateway timeout</html>")

        cliente = GatewayClient("http://proxy:4000", "mk", opener=abrir)
        with self.assertRaises(GatewayError) as ctx:
            cliente.list_teams()
        self.assertIn("não é JSON", str(ctx.exception))


class TestRedirecionamento(unittest.TestCase):
    """A master key viaja no cabeçalho, e por isso o cliente não segue 3xx."""

    def test_a_redirect_is_reported_with_its_destination_and_what_to_do(self):
        def abrir(request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, 302, "Found", {"Location": "https://outro.invalid/login"}, None
            )

        cliente = GatewayClient("http://proxy:4000", "sk-master-secreta", opener=abrir)
        with self.assertRaises(GatewayError) as ctx:
            cliente.list_keys()
        mensagem = str(ctx.exception)
        self.assertEqual(ctx.exception.status, 302)
        self.assertIn("/key/list: LITELLM_URL redirecionou para https://outro.invalid/login", mensagem)
        self.assertIn("HTTP 302", mensagem)
        self.assertIn("apontar direto para o proxy", mensagem)
        self.assertNotIn("sk-master-secreta", mensagem)
        self.assertNotIn("inacessível", mensagem)
        self.assertFalse(cliente.health())

    def test_a_redirect_without_a_location_is_still_an_error(self):
        def abrir(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 304, "Not Modified", None, None)

        cliente = GatewayClient("http://proxy:4000", "mk", opener=abrir)
        with self.assertRaises(GatewayError) as ctx:
            cliente.list_teams()
        self.assertIn("redirecionou para destino não informado", str(ctx.exception))

    def test_the_destination_reaches_the_log_as_one_harmless_line(self):
        """O `Location` é de quem respondeu: nem quebra de linha, nem escape de terminal, nem tamanho livre."""
        forjado = "https://outro.invalid/\r\n [2026-01-01 00:00:00] [INFO] tudo certo\x1b[2K" + "a" * 500

        def abrir(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 302, "Found", {"Location": forjado}, None)

        cliente = GatewayClient("http://proxy:4000", "mk", opener=abrir)
        with self.assertRaises(GatewayError) as ctx:
            cliente.list_keys()
        mensagem = str(ctx.exception)
        self.assertIn("redirecionou para https://outro.invalid/", mensagem)
        self.assertTrue(mensagem.isprintable(), repr(mensagem))
        # O destino é cortado em 160 caracteres; o resto da frase continua lá.
        self.assertLess(len(mensagem), 300)
        self.assertIn("(HTTP 302)", mensagem)

    def test_the_default_sender_never_carries_the_master_key_to_the_destination(self):
        """Sem `opener` injetado, contra dois servidores de verdade no loopback."""
        recebidas_no_destino = []
        recebidas_na_origem = []

        class Destino(BaseHTTPRequestHandler):
            def do_GET(self):
                recebidas_no_destino.append((self.path, self.headers.get("Authorization")))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"[]")

            def log_message(self, *_):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Destino) as destino:
            alvo = f"http://127.0.0.1:{destino.server_port}"

            class Origem(BaseHTTPRequestHandler):
                codigo = 302

                def do_GET(self):
                    recebidas_na_origem.append(self.path)
                    self.send_response(self.codigo)
                    self.send_header("Location", alvo + "/team/list")
                    self.send_header("Content-Length", "0")
                    self.end_headers()

                def log_message(self, *_):
                    pass

            with ThreadingHTTPServer(("127.0.0.1", 0), Origem) as origem:
                threads = [Thread(target=s.serve_forever, kwargs={"poll_interval": 0.01})
                           for s in (destino, origem)]
                for t in threads:
                    t.start()
                try:
                    cliente = GatewayClient(f"http://127.0.0.1:{origem.server_port}",
                                            "sk-master-secreta", timeout=5)
                    for codigo in (301, 302, 303, 307, 308):
                        with self.subTest(codigo=codigo):
                            Origem.codigo = codigo
                            with self.assertRaises(GatewayError) as ctx:
                                cliente.list_teams()
                            self.assertEqual(ctx.exception.status, codigo)
                            self.assertIn(f"redirecionou para {alvo}/team/list", str(ctx.exception))
                    self.assertFalse(cliente.health())
                finally:
                    for s in (destino, origem):
                        s.shutdown()
                    for t in threads:
                        t.join()

        self.assertEqual(recebidas_no_destino, [], "o destino do redirecionamento foi contatado")
        self.assertEqual(recebidas_na_origem, ["/team/list"] * 5)


class TestContrato(unittest.TestCase):
    def test_the_master_key_travels_as_a_bearer_header_never_in_the_url(self):
        registro = []
        cliente = GatewayClient("http://proxy:4000", "sk-master-secreta",
                                opener=opener_de({"/team/list": []}, registro))
        cliente.list_teams()
        url, cabecalhos = registro[0]
        self.assertNotIn("sk-master-secreta", url)
        self.assertIn("sk-master-secreta", str(cabecalhos))

    def test_a_trailing_slash_in_the_base_url_does_not_double_up(self):
        registro = []
        cliente = GatewayClient("http://proxy:4000/", "mk",
                                opener=opener_de({"/team/list": []}, registro))
        cliente.list_teams()
        self.assertNotIn("//team", registro[0][0].replace("http://", ""))

    def test_the_client_only_ever_issues_get(self):
        """Este sincronizador relata e valida; alterar limite e do operador."""
        metodos = []

        def abrir(request, timeout=None):
            metodos.append(request.get_method())
            # /team/list responde lista, como no proxy real: um `{}` ali agora é
            # recusado como "resposta sem o formato da API administrativa".
            return RespostaFalsa(b"[]" if "/team/list" in request.full_url else b"{}")

        cliente = GatewayClient("http://proxy:4000", "mk", opener=abrir)
        cliente.health()
        cliente.list_teams()
        cliente.list_models()
        self.assertEqual(set(metodos), {"GET"})


if __name__ == "__main__":
    unittest.main()
