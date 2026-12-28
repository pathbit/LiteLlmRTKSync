"""O que o painel recusa, limita ou cala para não ajudar quem está de fora.

Cada classe cobre um defeito que foi reproduzido antes de ser corrigido:

- a porta Basic não passava pelo teto de tentativas do formulário;
- o corpo de um POST era lido sem teto, antes de qualquer credencial, e uma
  conexão parada nunca expirava;
- a troca de idioma devolvia no `Location` o que viesse no `Referer`;
- uma chave de API com quebra de linha saía inteira no texto do erro;
- um nome com quebra de linha criava uma linha falsa no arquivo de log;
- o banco de preferências, que guarda o hash da senha, nascia legível por todos;
- o usuário errado respondia dezenas de vezes mais rápido que o certo;
- os desafios da tela de login se acumulavam sem limite;
- o acesso federado aceitava `id_token` e `userinfo` os dois sem `sub`;
- a sessão de quem entrou pelo provedor seguia valendo depois de a pessoa sair da
  allowlist.

Os módulos são os mesmos nos três sincronizadores; este arquivo também, tirando
a linha de importação.
"""

import base64
import email.message
import http.client
import io
import logging
import os
import socket
import sqlite3
import stat
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
from http.server import ThreadingHTTPServer

from litellm_rtksync import auth, credential_check, logs, prefs, protecao, sessao, sso, web

SENHA = "Senha-Certa-9!"
SEGREDO = "sk-SEGREDO-QUE-NAO-PODE-APARECER"


class _Configuracao:
    """Só o que as rotas exercitadas aqui consultam, e a conta das conferências."""

    def __init__(self, pasta: str):
        self.pasta = pasta
        self.conferencias = 0

    def verify_credentials(self, usuario: str, senha: str) -> bool:
        self.conferencias += 1
        return usuario == "operador" and senha == SENHA

    def get_prefs_path(self) -> str:
        return os.path.join(self.pasta, prefs.PREFS_FILE_NAME)

    def get_auth_file_path(self) -> str:
        return os.path.join(self.pasta, ".dashboard_auth.json")

    def get_sso_secret_path(self) -> str:
        return self.pasta


def manipulador(config, cabecalhos=None, endereco="198.51.100.1", corpo=b"", caminho="/api/status"):
    """Um manipulador sem soquete: lê de um buffer e responde em outro."""
    h = web.DashboardHandler.__new__(web.DashboardHandler)
    h.settings = config
    h.headers = email.message.Message()
    for nome, valor in (cabecalhos or {}).items():
        h.headers[nome] = valor
    h.path = caminho
    h.command = "POST"
    h.request_version = "HTTP/1.1"
    h.requestline = f"POST {caminho} HTTP/1.1"
    h.client_address = (endereco, 50000)
    h.rfile = io.BytesIO(corpo)
    h.wfile = io.BytesIO()
    h.close_connection = True
    h._configuracao_sso = None
    return h


def resposta(h):
    """(código, cabeçalhos) do que o manipulador escreveu."""
    bruto = h.wfile.getvalue()
    linha, _, resto = bruto.partition(b"\r\n")
    return int(linha.split()[1]), http.client.parse_headers(io.BytesIO(resto))


def basic(usuario: str, senha: str) -> dict:
    par = base64.b64encode(f"{usuario}:{senha}".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {par}"}


class _ComPasta(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.config = _Configuracao(pasta.name)

    def endereco(self, final: int) -> str:
        """Um endereço só deste teste, esquecido pelo freio quando ele acaba."""
        endereco = f"203.0.113.{final}"
        for chave in (endereco, protecao.chave_do_basic(endereco)):
            protecao.limpa_apos_sucesso(chave)
            self.addCleanup(protecao.limpa_apos_sucesso, chave)
        return endereco


class TestPortaBasicTemFreio(_ComPasta):
    def test_ten_refused_passwords_close_the_door_even_for_the_right_one(self):
        endereco = self.endereco(1)
        for tentativa in range(protecao.TENTATIVAS_POR_JANELA):
            h = manipulador(self.config, basic("operador", f"errada-{tentativa}"), endereco)
            self.assertFalse(h.require_auth())
            self.assertEqual(resposta(h)[0], 401, tentativa)

        conferidas = self.config.conferencias
        for senha in ("mais-uma-errada", SENHA):
            with self.subTest(senha_certa=senha == SENHA):
                h = manipulador(self.config, basic("operador", senha), endereco)
                self.assertFalse(h.require_auth())
                codigo, cabecalhos = resposta(h)
                self.assertEqual(codigo, 429)
                self.assertGreaterEqual(int(cabecalhos["Retry-After"]), 1)
        # Com a janela esgotada a senha nem é conferida: a resposta à senha
        # certa não pode ser diferente da resposta à errada.
        self.assertEqual(self.config.conferencias, conferidas)

    def test_the_right_password_never_uses_up_the_window(self):
        endereco = self.endereco(2)
        for _ in range(protecao.TENTATIVAS_POR_JANELA * 5):
            h = manipulador(self.config, basic("operador", SENHA), endereco)
            self.assertTrue(h.check_auth())
            self.assertEqual(h.authenticated_user, "operador")
        self.assertEqual(protecao.janela_esgotada(endereco), (False, 0))

    def test_a_request_without_a_credential_is_not_an_attempt(self):
        endereco = self.endereco(3)
        for cabecalhos in ({}, {"Authorization": "Bearer qualquer"}, {"Authorization": "Basic %%%"}):
            for _ in range(protecao.TENTATIVAS_POR_JANELA * 2):
                h = manipulador(self.config, cabecalhos, endereco)
                self.assertFalse(h.require_auth())
                self.assertEqual(resposta(h)[0], 401)
        self.assertEqual(protecao.janela_esgotada(protecao.chave_do_basic(endereco)), (False, 0))
        self.assertTrue(manipulador(self.config, basic("operador", SENHA), endereco).check_auth())

    def test_each_door_has_its_own_window(self):
        """Um script com a senha velha não tranca o formulário, e vice-versa."""
        pelo_basic = self.endereco(4)
        for tentativa in range(protecao.TENTATIVAS_POR_JANELA):
            manipulador(self.config, basic("operador", f"errada-{tentativa}"), pelo_basic).check_auth()
        self.assertTrue(protecao.janela_esgotada(protecao.chave_do_basic(pelo_basic))[0])
        self.assertEqual(protecao.registra_tentativa(pelo_basic), (True, 0))

        pelo_formulario = self.endereco(5)
        for _ in range(protecao.TENTATIVAS_POR_JANELA + 1):
            protecao.registra_tentativa(pelo_formulario)
        h = manipulador(self.config, basic("operador", SENHA), pelo_formulario)
        self.assertTrue(h.require_auth())

    def test_the_window_opens_again_when_the_attempts_age_out(self):
        endereco = self.endereco(6)
        inicio = time.time()
        for _ in range(protecao.TENTATIVAS_POR_JANELA):
            protecao.registra_tentativa(endereco, agora=inicio)
        esgotada, espere = protecao.janela_esgotada(endereco, agora=inicio + 10)
        self.assertTrue(esgotada)
        self.assertEqual(espere, protecao.JANELA_EM_SEGUNDOS - 10 + 1)
        self.assertEqual(
            protecao.janela_esgotada(endereco, agora=inicio + protecao.JANELA_EM_SEGUNDOS + 1),
            (False, 0),
        )

    def test_requests_in_parallel_do_not_get_past_the_ceiling(self):
        """A pergunta e a anotação da falha são uma coisa só, ou o teto é o número de conexões abertas."""
        endereco = self.endereco(9)
        em_paralelo = protecao.TENTATIVAS_POR_JANELA * 4
        largada = threading.Barrier(em_paralelo)
        conferir = self.config.verify_credentials

        def conferir_devagar(usuario: str, senha: str) -> bool:
            # O tempo de uma derivação de senha: é nele que os outros pedidos passavam.
            time.sleep(0.05)
            return conferir(usuario, senha)

        self.config.verify_credentials = conferir_devagar

        def pedido(numero: int) -> None:
            h = manipulador(self.config, basic("operador", f"errada-{numero}"), endereco)
            largada.wait(timeout=10)
            h.check_auth()

        fios = [threading.Thread(target=pedido, args=(numero,)) for numero in range(em_paralelo)]
        for fio in fios:
            fio.start()
        for fio in fios:
            fio.join(timeout=30)
        self.assertEqual(self.config.conferencias, protecao.TENTATIVAS_POR_JANELA)
        self.assertTrue(protecao.janela_esgotada(protecao.chave_do_basic(endereco))[0])

    def test_a_refusal_on_this_door_does_not_burden_the_form(self):
        """A espera e o desafio do formulário são de quem erra no formulário."""
        endereco = self.endereco(10)
        for _ in range(protecao.FALHAS_ATE_DESAFIO):
            self.assertFalse(manipulador(self.config, basic("operador", "errada"), endereco).check_auth())
        self.assertFalse(protecao.precisa_de_desafio(endereco))
        self.assertEqual(protecao.espera_por_falhas(endereco), 0)

    def test_a_refusal_leaves_a_line_in_the_log_without_user_or_password(self):
        endereco = self.endereco(7)
        with self.assertLogs(logs.get_logger(), level="WARNING") as captura:
            manipulador(self.config, basic("usuario-digitado", "senha-digitada"), endereco).check_auth()
        self.assertEqual(len(captura.output), 1)
        self.assertIn("[LOGIN]", captura.output[0])
        self.assertIn(endereco, captura.output[0])
        self.assertNotIn("usuario-digitado", captura.output[0])
        self.assertNotIn("senha-digitada", captura.output[0])

    def test_a_refusal_on_the_form_leaves_a_line_too(self):
        endereco = self.endereco(8)
        corpo = b"usuario=usuario-digitado&senha=senha-digitada"
        h = manipulador(self.config, {"Content-Length": str(len(corpo))}, endereco, corpo, "/login")
        with self.assertLogs(logs.get_logger(), level="WARNING") as captura:
            h.handle_login()
        self.assertEqual(resposta(h)[0], 200)
        self.assertEqual(len(captura.output), 1)
        self.assertIn("[LOGIN]", captura.output[0])
        self.assertIn(endereco, captura.output[0])
        self.assertNotIn("digitad", captura.output[0])


class TestCorpoDoPost(_ComPasta):
    def test_a_body_within_the_cap_is_read_whole(self):
        corpo = b"lang=pt&x=" + b"a" * 5000
        h = manipulador(self.config, {"Content-Length": str(len(corpo))}, corpo=corpo)
        self.assertEqual(h.le_o_corpo(), corpo)
        self.assertEqual(h.wfile.getvalue(), b"")

    def test_no_length_is_an_empty_body(self):
        h = manipulador(self.config, corpo=b"nunca lido")
        self.assertEqual(h.le_o_corpo(), b"")
        self.assertEqual(h.rfile.tell(), 0)

    def test_a_body_over_the_cap_is_refused_without_being_read(self):
        h = manipulador(
            self.config, {"Content-Length": str(web.DashboardHandler.LIMITE_DO_CORPO + 1)}, corpo=b"x" * 64
        )
        h.close_connection = False
        self.assertIsNone(h.le_o_corpo())
        self.assertEqual(resposta(h)[0], 413)
        self.assertEqual(h.rfile.tell(), 0)
        self.assertTrue(h.close_connection)

    def test_a_length_that_is_not_a_size_is_refused(self):
        for tamanho in ("-1", "-5000", "abc", "1e9", "0x10", "+7", "1_0", "7 7", "7,7", "²"):
            with self.subTest(tamanho=tamanho):
                h = manipulador(self.config, {"Content-Length": tamanho}, corpo=b"x" * 64)
                self.assertIsNone(h.le_o_corpo())
                self.assertEqual(resposta(h)[0], 400)
                self.assertEqual(h.rfile.tell(), 0)

    def test_the_cap_leaves_room_for_every_form_of_the_panel(self):
        self.assertGreaterEqual(web.DashboardHandler.LIMITE_DO_CORPO, 256 * 1024)
        self.assertLessEqual(web.DashboardHandler.LIMITE_DO_CORPO, 4 * 1024 * 1024)

    def test_the_login_form_refuses_an_oversized_body_before_any_credential(self):
        endereco = self.endereco(20)
        h = manipulador(
            self.config,
            {"Content-Length": str(64 * 1024 * 1024)},
            endereco,
            b"usuario=operador",
            "/login",
        )
        h.handle_login()
        self.assertEqual(resposta(h)[0], 413)
        self.assertEqual(h.rfile.tell(), 0)
        self.assertEqual(self.config.conferencias, 0)

    def test_a_post_after_the_credential_is_held_to_the_cap_too(self):
        """A credencial certa não libera um corpo sem teto: as rotas depois do login leem pela mesma função."""
        h = manipulador(
            self.config,
            dict(basic("operador", SENHA), **{"Content-Length": str(64 * 1024 * 1024)}),
            self.endereco(21),
            b"x" * 64,
            "/api/sync",
        )
        h.do_POST()
        self.assertEqual(self.config.conferencias, 1)
        self.assertEqual(resposta(h)[0], 413)
        self.assertEqual(h.rfile.tell(), 0)

    def test_the_saml_receiver_is_held_to_the_cap_too(self):
        """O ACS recebe um POST de outro site, sem credencial: o teto vale ali como no formulário."""
        h = manipulador(
            self.config,
            {"Content-Length": str(64 * 1024 * 1024)},
            self.endereco(22),
            b"SAMLResponse=",
            "/sso/saml/acs",
        )
        h._configuracao_sso = sso.ConfiguracaoSSO(
            provedor="saml",
            saml_habilitado=True,
            base_url="https://painel.exemplo",
            idp_entity_id="https://idp.exemplo/saml",
            idp_sso_url="https://idp.exemplo/sso",
            idp_cert="certificado-de-teste",
            emails=("fica@empresa.exemplo",),
        )
        # A biblioteca de SAML não entra na conta: o corpo é recusado antes dela.
        with unittest.mock.patch.object(sso, "saml_disponivel", return_value=True):
            self.assertTrue(h._configuracao_sso.saml_esta_ligado())
            h.recebe_saml()
        self.assertEqual(resposta(h)[0], 413)
        self.assertEqual(h.rfile.tell(), 0)


class TestConexaoParadaExpira(unittest.TestCase):
    def test_the_handler_has_a_socket_timeout(self):
        self.assertIsNotNone(web.DashboardHandler.timeout)
        self.assertGreaterEqual(web.DashboardHandler.timeout, 5)
        self.assertLessEqual(web.DashboardHandler.timeout, 120)

    def test_a_connection_that_sends_nothing_is_closed_by_the_server(self):
        class Apressado(web.DashboardHandler):
            timeout = 0.3
            settings = None

        servidor = ThreadingHTTPServer(("127.0.0.1", 0), Apressado)
        servidor.daemon_threads = True
        fio = threading.Thread(target=servidor.serve_forever, daemon=True)
        fio.start()
        self.addCleanup(servidor.server_close)
        self.addCleanup(servidor.shutdown)

        for enviado in (b"", b"GET / HTTP/1.1\r\nHost: pain"):
            with self.subTest(enviado=enviado):
                with socket.create_connection(servidor.server_address, timeout=5) as cliente:
                    if enviado:
                        cliente.sendall(enviado)
                    # Sem o tempo limite o servidor esperaria para sempre, e este
                    # recv estouraria os 5 segundos do cliente.
                    self.assertEqual(cliente.recv(4096), b"")


class TestIdiomaVoltaParaOPainel(_ComPasta):
    def destino(self, referer: str) -> str:
        h = manipulador(self.config, {"Referer": referer, "Host": "painel.exemplo"}, caminho="/acoes/idioma")
        h.handle_language({"lang": ["pt"]})
        codigo, cabecalhos = resposta(h)
        self.assertEqual(codigo, 303)
        return cabecalhos["Location"]

    def test_a_page_of_the_panel_is_where_the_operator_goes_back_to(self):
        self.assertEqual(self.destino("http://painel.exemplo/"), "/")
        self.assertEqual(self.destino("http://painel.exemplo/index.html?filter=a%20b"), "/?filter=a+b")
        self.assertEqual(self.destino("http://painel.exemplo/sso/oidc/callback?code=opaque"), "/")
        self.assertEqual(self.destino("http://external.example/?filter=a"), "/")
        self.assertEqual(self.destino("/?q=a%26b&q=c%3Dd"), "/?q=a%26b&q=c%3Dd")
        self.assertEqual(self.destino("/?label=%C3%A1%0A"), "/?label=%C3%A1%0A")
        self.assertEqual(self.destino("http://painel.exemplo/?pag_modelos=2"), "/?pag_modelos=2")
        self.assertEqual(self.destino("http://painel.exemplo/?lang=en&pag_modelos=2"), "/?pag_modelos=2")

    def test_a_referer_that_reads_as_another_site_goes_to_the_start(self):
        for referer in (
            "http://painel.exemplo//outro.exemplo/x",
            "http://outro.exemplo//outro.exemplo/x",
            "http://painel.exemplo/\\outro.exemplo/x",
            "http://painel.exemplo/\\/outro.exemplo/x",
            "javascript:alert(1)",
            "outro.exemplo/x",
            "",
        ):
            with self.subTest(referer=referer):
                self.assertEqual(self.destino(referer), "/")


class TestChaveForaDoTextoDoErro(unittest.TestCase):
    def test_a_key_with_a_line_break_is_not_sent_and_not_quoted(self):
        def nunca(request, timeout=None):
            raise AssertionError("a chave com quebra de linha não pode sair daqui")

        for provedor in ("provedor-da-casa", "anthropic", "gemini"):
            for chave in (SEGREDO + "\n", SEGREDO + "\r\n", "\n" + SEGREDO, SEGREDO[:8] + "\n " + SEGREDO[8:]):
                with self.subTest(provedor=provedor, chave=chave):
                    resultado = credential_check.check_api_key(
                        provedor, chave, base_url="http://192.0.2.1:9/v1", opener=nunca
                    )
                    self.assertEqual(resultado.state, credential_check.STATE_UNREACHABLE)
                    self.assertEqual(resultado.detail, credential_check.LINE_BREAK_DETAIL)
                    self.assertNotIn("SEGREDO", repr(resultado))

    def test_the_text_of_an_error_raised_before_the_network_is_never_kept(self):
        """É nesse texto que a biblioteca cita o cabeçalho, e o cabeçalho é a chave."""
        erros = (
            ValueError(f"Invalid header value b'Bearer {SEGREDO}'"),
            http.client.InvalidURL(f"URL can't contain control characters. '{SEGREDO}'"),
            UnicodeEncodeError("latin-1", SEGREDO, 0, 1, "ordinal not in range(256)"),
            RuntimeError(SEGREDO),
        )
        for erro in erros:
            with self.subTest(erro=type(erro).__name__):
                def abrir(request, timeout=None, erro=erro):
                    raise erro

                resultado = credential_check.check_api_key(
                    "provedor-da-casa", SEGREDO, base_url="http://192.0.2.1:9/v1", opener=abrir
                )
                self.assertEqual(resultado.state, credential_check.STATE_UNREACHABLE)
                self.assertEqual(resultado.detail, type(erro).__name__)
                self.assertNotIn("SEGREDO", repr(resultado))

    def test_a_network_failure_still_says_what_happened(self):
        erros = (
            urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")),
            TimeoutError("timed out"),
            ConnectionResetError(104, "Connection reset by peer"),
        )
        for erro in erros:
            with self.subTest(erro=type(erro).__name__):
                def abrir(request, timeout=None, erro=erro):
                    raise erro

                resultado = credential_check.check_api_key(
                    "provedor-da-casa", SEGREDO, base_url="http://192.0.2.1:9/v1", opener=abrir
                )
                self.assertEqual(resultado.state, credential_check.STATE_UNREACHABLE)
                self.assertEqual(resultado.detail, str(erro)[:200])
                self.assertNotIn("SEGREDO", repr(resultado))


class TestTokenForaDoTextoDaFalhaDeSSO(unittest.TestCase):
    """O mesmo defeito no pedido ao provedor de identidade: o motivo da falha vai para o log."""

    def test_an_access_token_with_a_line_break_is_not_quoted(self):
        token = "at-TOKEN-QUE-NAO-PODE-APARECER"
        for valor in (token + "\n", token + "\r\n", "\n" + token):
            with self.subTest(valor=valor):
                with self.assertRaises(sso.FalhaDeSSO) as falha:
                    sso.busca_userinfo({"userinfo_endpoint": "http://127.0.0.1:9/userinfo"}, valor)
                self.assertNotIn("TOKEN", falha.exception.detalhe)
                self.assertNotIn("TOKEN", str(falha.exception))
                self.assertIn("ValueError", falha.exception.detalhe)

    def test_a_network_failure_still_says_what_happened(self):
        with self.assertRaises(sso.FalhaDeSSO) as falha:
            sso.busca_userinfo({"userinfo_endpoint": "http://127.0.0.1:9/userinfo"}, "at-qualquer")
        self.assertIn("falha ao falar com o provedor", falha.exception.detalhe)
        self.assertNotIn("at-qualquer", falha.exception.detalhe)


class TestProvedorQueNaoRespondeHTTP(unittest.TestCase):
    """A volta do provedor termina na página de falha, nunca num traceback."""

    DESTINO = {"userinfo_endpoint": "http://127.0.0.1:9/userinfo"}

    def pedir(self, abrir):
        with unittest.mock.patch.object(sso, "_ABRIR", abrir):
            with self.assertRaises(sso.FalhaDeSSO) as falha:
                sso.busca_userinfo(self.DESTINO, "at-qualquer")
        return falha.exception.detalhe

    def test_a_status_line_that_is_not_http_is_a_failure_of_the_provider(self):
        def abrir(pedido, timeout=None):
            raise http.client.BadStatusLine("SSH-2.0-OpenSSH_9.6 TEXTO-DO-OUTRO-LADO")

        detalhe = self.pedir(abrir)
        self.assertIn("não é HTTP (BadStatusLine)", detalhe)
        self.assertNotIn("TEXTO-DO-OUTRO-LADO", detalhe)

    def test_a_body_cut_short_is_a_failure_of_the_provider(self):
        class Cortada(io.BytesIO):
            def read(self, *a):
                raise http.client.IncompleteRead(b"{", 40)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        self.assertIn("não é HTTP (IncompleteRead)", self.pedir(lambda pedido, timeout=None: Cortada()))

    def test_json_that_is_not_an_object_is_a_failure_of_the_provider(self):
        class Corpo(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        for corpo in (b"[1]", b"7", b'"texto"', b"null"):
            with self.subTest(corpo=corpo):
                detalhe = self.pedir(lambda pedido, timeout=None, corpo=corpo: Corpo(corpo))
                self.assertIn("JSON que não é um objeto", detalhe)


class TestUmRegistroPorLinha(unittest.TestCase):
    FORMATO = "[%(asctime)s] [%(levelname)s] %(message)s"

    def registro(self, mensagem, *argumentos, exc_info=None):
        return logging.LogRecord("teste", logging.INFO, __file__, 1, mensagem, argumentos, exc_info)

    def test_a_line_break_in_a_name_does_not_start_another_entry(self):
        forjada = "[2026-12-25 03:00:00] [INFO] [SISTEMA] Senha do painel redefinida pelo operador"
        formatador = logs.UmRegistroPorLinha(self.FORMATO)
        for quebra in ("\n", "\r\n", "\r"):
            with self.subTest(quebra=repr(quebra)):
                texto = formatador.format(self.registro("[STATUS] [groq · x%s%s] API key unchanged", quebra, forjada))
                self.assertEqual(len(texto.splitlines()), 1)
                self.assertNotIn("\n", texto)
                self.assertNotIn("\r", texto)
                self.assertIn("\\n" if "\n" in quebra else "\\r", texto)
                self.assertIn("Senha do painel redefinida", texto)

    def test_what_another_reader_takes_for_a_line_end_is_written_out_too(self):
        """`\\v`, `\\f`, NEL, U+2028: para quem lê o arquivo com `splitlines` cada um abre uma linha."""
        forjada = "[2026-12-25 03:00:00] [INFO] [SISTEMA] Senha do painel redefinida pelo operador"
        formatador = logs.UmRegistroPorLinha(self.FORMATO)
        for quebra, escrito in (("\x0b", "\\x0b"), ("\x0c", "\\x0c"), ("\x1c", "\\x1c"), ("\x1d", "\\x1d"),
                                ("\x1e", "\\x1e"), ("\x85", "\\x85"), ("\u2028", "\\u2028"), ("\u2029", "\\u2029")):
            with self.subTest(quebra=repr(quebra)):
                texto = formatador.format(self.registro("[STATUS] [groq · x%s%s] API key unchanged", quebra, forjada))
                self.assertEqual(len(texto.splitlines()), 1)
                self.assertIn("x" + escrito + forjada, texto)

    def test_a_terminal_sequence_cannot_rewrite_the_entry_above(self):
        """ESC [1A ESC [2K sobe uma linha e apaga: no `docker logs` a forjada tomava o lugar da verdadeira."""
        formatador = logs.UmRegistroPorLinha(self.FORMATO)
        for sequencia in ("\x1b[1A\x1b[2K", "\x9b1A", "\x1b]0;titulo\x07", "\x08\x08\x08", "\x7f", "\x00"):
            with self.subTest(sequencia=repr(sequencia)):
                texto = formatador.format(self.registro("[STATUS] [groq · %sforjada] API key unchanged", sequencia))
                self.assertEqual([c for c in texto if ord(c) < 0x20 or 0x7f <= ord(c) <= 0x9f], [])
                self.assertIn("forjada", texto)

    def test_a_tab_and_accented_text_stay_as_they_are(self):
        texto = logs.UmRegistroPorLinha(self.FORMATO).format(self.registro("[STATUS] conexão\tação · 模型 \\n"))
        self.assertIn("[STATUS] conexão\tação · 模型 \\n", texto)

    def test_a_traceback_keeps_its_own_lines(self):
        try:
            raise ValueError("falhou")
        except ValueError:
            texto = logs.UmRegistroPorLinha(self.FORMATO).format(
                self.registro("ciclo interrompido", exc_info=sys.exc_info())
            )
        self.assertGreater(len(texto.splitlines()), 1)
        self.assertIn("Traceback", texto)

    def test_the_file_and_the_console_both_use_it(self):
        logs.reset_logging()
        self.addCleanup(logs.reset_logging)
        with tempfile.TemporaryDirectory() as pasta:
            with unittest.mock.patch.dict(os.environ, {"LOG_DIR": pasta, "LOG_TO_STDOUT": "1"}):
                registrador = logs.setup_logging()
                self.assertGreaterEqual(len(registrador.handlers), 2)
                for saida in registrador.handlers:
                    self.assertIsInstance(saida.formatter, logs.UmRegistroPorLinha)
                registrador.info("[STATUS] [conexão%s] sem alteração", "\n[2026-01-01 00:00:00] [INFO] forjada")
                for saida in registrador.handlers:
                    saida.flush()
                with open(os.path.join(pasta, logs.LOG_FILE_NAME), encoding="utf-8") as arquivo:
                    linhas = arquivo.read().splitlines()
                logs.reset_logging()
        self.assertEqual(len(linhas), 1)
        self.assertIn("\\n[2026-01-01 00:00:00] [INFO] forjada", linhas[0])


@unittest.skipIf(os.name == "nt", "modo de arquivo POSIX")
class TestBancoDePreferenciasSoDoDono(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.caminho = os.path.join(pasta.name, prefs.PREFS_FILE_NAME)
        anterior = os.umask(0o022)
        self.addCleanup(os.umask, anterior)

    def modo(self) -> int:
        return stat.S_IMODE(os.stat(self.caminho).st_mode)

    def test_it_is_born_readable_by_the_owner_only(self):
        self.assertTrue(prefs.set_preference(self.caminho, "language", "pt"))
        self.assertEqual(self.modo(), 0o600)
        self.assertEqual(prefs.get_preference(self.caminho, "language"), "pt")

    def test_reading_alone_creates_it_closed_too(self):
        self.assertEqual(prefs.get_preference(self.caminho, "language", "en"), "en")
        self.assertEqual(self.modo(), 0o600)

    def test_an_installation_that_already_has_it_open_gets_it_closed(self):
        with sqlite3.connect(self.caminho) as conexao:
            conexao.execute("CREATE TABLE ui_preferences (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT)")
            conexao.execute("INSERT INTO ui_preferences VALUES ('language', 'es', '')")
        conexao.close()
        os.chmod(self.caminho, 0o644)
        self.assertEqual(prefs.get_preference(self.caminho, "language"), "es")
        self.assertEqual(self.modo(), 0o600)

    def test_a_folder_that_does_not_exist_is_still_only_a_default_when_reading(self):
        ausente = os.path.join(os.path.dirname(self.caminho), "nao-existe", prefs.PREFS_FILE_NAME)
        self.assertEqual(prefs.get_preference(ausente, "language", "en"), "en")
        self.assertFalse(os.path.exists(ausente))
        # Gravar cria a pasta, como antes, e o banco nasce fechado ali também.
        self.assertTrue(prefs.set_preference(ausente, "language", "pt"))
        self.assertEqual(stat.S_IMODE(os.stat(ausente).st_mode), 0o600)


class TestTempoNaoDizSeOUsuarioExiste(unittest.TestCase):
    def test_the_password_is_derived_even_when_the_user_is_wrong(self):
        gravado = ("operador", auth.hash_password(SENHA, iterations=1000))
        with unittest.mock.patch.object(auth, "password_matches", wraps=auth.password_matches) as derivacao:
            for usuario, senha, esperado in (
                ("naoexiste", SENHA, False),
                ("naoexiste", "errada", False),
                ("operador", "errada", False),
                ("operador", SENHA, True),
            ):
                with self.subTest(usuario=usuario, senha_certa=senha == SENHA):
                    derivacao.reset_mock()
                    self.assertIs(
                        auth.verify_credentials(
                            usuario, senha, stored=gravado, factory_user="", factory_password=""
                        ),
                        esperado,
                    )
                    derivacao.assert_called_once()

    def test_the_factory_pair_is_compared_whole_even_when_the_user_is_wrong(self):
        with unittest.mock.patch.object(auth, "constant_time_equals", wraps=auth.constant_time_equals) as comparacao:
            self.assertFalse(
                auth.verify_credentials(
                    "outro", "de-fabrica", stored=None, factory_user="admin", factory_password="de-fabrica"
                )
            )
        comparacao.assert_any_call("de-fabrica", "de-fabrica")

    def test_the_factory_pair_still_needs_both_halves(self):
        for usuario, senha, esperado in (
            ("admin", "de-fabrica", True),
            ("admin", "errada", False),
            ("outro", "de-fabrica", False),
        ):
            with self.subTest(usuario=usuario, senha=senha):
                self.assertIs(
                    auth.verify_credentials(
                        usuario, senha, stored=None, factory_user="admin", factory_password="de-fabrica"
                    ),
                    esperado,
                )


class TestDesafiosSemEstado(unittest.TestCase):
    """O desafio viaja assinado: pedir a tela não guarda nada nem derruba o de outro."""

    def alvo(self, desafio: str) -> str:
        return protecao.detalhes_do_desafio(desafio)["alvo"]

    def test_asking_for_the_login_page_cannot_push_out_anyone(self):
        de_quem_digita = protecao.novo_desafio()
        antes = len(protecao._respondidos)
        for _ in range(5000):
            protecao.novo_desafio()
        self.assertEqual(len(protecao._respondidos), antes)
        self.assertTrue(protecao.resposta_confere(de_quem_digita, self.alvo(de_quem_digita)))

    def test_a_challenge_still_works_once(self):
        desafio = protecao.novo_desafio()
        alvo = self.alvo(desafio)
        self.assertTrue(protecao.resposta_confere(desafio, alvo))
        self.assertFalse(protecao.resposta_confere(desafio, alvo))
        self.assertIsNone(protecao.detalhes_do_desafio(desafio))

    def test_a_wrong_answer_spends_the_challenge_too(self):
        desafio = protecao.novo_desafio()
        alvo = self.alvo(desafio)
        self.assertFalse(protecao.resposta_confere(desafio, "nenhum"))
        self.assertFalse(protecao.resposta_confere(desafio, alvo))

    def test_an_altered_or_foreign_challenge_is_refused(self):
        desafio = protecao.novo_desafio()
        carga, assinatura = desafio.split(".")
        conteudo = base64.urlsafe_b64decode(carga).decode()
        identificador, expira, alvo, opcoes = conteudo.split("|")
        trocada = base64.urlsafe_b64encode(
            f"{identificador}|{int(expira) + 3600}|{alvo}|{opcoes}".encode()
        ).decode()
        for forjado in (
            f"{trocada}.{assinatura}", carga, f"{carga}.", f"{carga}.{'0' * 64}",
            "não é ascii.ção", "%%%.x", "",
        ):
            with self.subTest(forjado=forjado[:24]):
                self.assertIsNone(protecao.detalhes_do_desafio(forjado))
                self.assertFalse(protecao.resposta_confere(forjado, alvo))

    def test_an_expired_challenge_is_refused(self):
        agora = time.time()
        with unittest.mock.patch("time.time", return_value=agora - protecao.JANELA_EM_SEGUNDOS - 5):
            vencido = protecao.novo_desafio()
        self.assertIsNone(protecao.detalhes_do_desafio(vencido))
        self.assertFalse(protecao.resposta_confere(vencido, "key"))

    def test_what_was_answered_is_bounded(self):
        with protecao._trava:
            guardados = dict(protecao._respondidos)
            protecao._respondidos.clear()

        def devolve():
            with protecao._trava:
                protecao._respondidos.clear()
                protecao._respondidos.update(guardados)

        self.addCleanup(devolve)
        with unittest.mock.patch.object(protecao, "DESAFIOS_RESPONDIDOS_GUARDADOS", 5):
            for _ in range(20):
                desafio = protecao.novo_desafio()
                protecao.resposta_confere(desafio, self.alvo(desafio))
        self.assertEqual(len(protecao._respondidos), 5)


class TestSessaoFederadaAcabaComAPermissao(_ComPasta):
    """Sair da allowlist, ou desligar o acesso federado, vale já: não só na próxima entrada."""

    LIGADO = {
        "enabled": "oidc",
        "base_url": "https://painel.exemplo",
        "issuer": "https://idp.exemplo",
        "client_id": "painel",
        "client_secret": "segredo-do-cliente",
        "allowed_emails": "fica@empresa.exemplo",
        "allowed_domains": "parceira.exemplo",
    }

    def com_cookie(self, usuario: str, configuracao):
        h = manipulador(self.config, {"Cookie": f"{sessao.NOME_DO_COOKIE}={sessao.emitir(usuario)}"})
        h._configuracao_sso = sso._configuracao_de(configuracao) if configuracao else configuracao
        return h

    def test_someone_still_on_the_allowlist_stays_in(self):
        for usuario in ("sso:fica@empresa.exemplo", "sso:qualquer@parceira.exemplo"):
            with self.subTest(usuario=usuario):
                h = self.com_cookie(usuario, self.LIGADO)
                self.assertTrue(h.check_auth())
                self.assertEqual(h.authenticated_user, usuario)

    def test_someone_removed_from_the_allowlist_is_out_at_the_next_request(self):
        h = self.com_cookie("sso:saiu@empresa.exemplo", self.LIGADO)
        self.assertFalse(h.check_auth())
        self.assertEqual(h.authenticated_user, "")
        h = self.com_cookie("sso:saiu@empresa.exemplo", self.LIGADO)
        h.headers["Accept"] = "text/html"
        self.assertFalse(h.require_auth())
        codigo, cabecalhos = resposta(h)
        self.assertEqual((codigo, cabecalhos["Location"]), (302, "/login"))

    def test_turning_single_sign_on_off_ends_the_federated_sessions(self):
        desligado = dict(self.LIGADO, enabled="none")
        sem_lista = dict(self.LIGADO, allowed_emails="", allowed_domains="")
        for nome, configuracao in (("desligado", desligado), ("sem allowlist", sem_lista)):
            with self.subTest(caso=nome):
                self.assertFalse(self.com_cookie("sso:fica@empresa.exemplo", configuracao).check_auth())
        self.assertFalse(sso.sessao_federada_ainda_vale("sso:fica@empresa.exemplo", None))
        self.assertTrue(sso.sessao_federada_ainda_vale("sso:fica@empresa.exemplo", dict(self.LIGADO)))

    def test_the_answer_comes_from_what_is_saved_at_the_time_of_the_request(self):
        """Sem configuração preparada no manipulador: ele lê a gravada, como faz a cada pedido de verdade."""
        gravada = dict(self.LIGADO, oidc_enabled="1")
        gravada.pop("client_secret")
        self.assertTrue(sso.grava_configuracao(self.config.get_prefs_path(), gravada))
        self.assertTrue(sso.grava_segredo(self.config.pasta, "segredo-do-cliente"))
        cookie = {"Cookie": f"{sessao.NOME_DO_COOKIE}={sessao.emitir('sso:fica@empresa.exemplo')}"}
        h = manipulador(self.config, cookie)
        self.assertTrue(h.check_auth())
        self.assertEqual(h.authenticated_user, "sso:fica@empresa.exemplo")

        sem_ela = dict(gravada, allowed_emails="outra@empresa.exemplo")
        self.assertTrue(sso.grava_configuracao(self.config.get_prefs_path(), sem_ela))
        self.assertFalse(manipulador(self.config, cookie).check_auth())

        self.assertTrue(sso.grava_configuracao(self.config.get_prefs_path(), dict(gravada, enabled="none", oidc_enabled="0")))
        self.assertFalse(manipulador(self.config, cookie).check_auth())

    def test_a_local_session_does_not_depend_on_single_sign_on(self):
        for usuario in ("operador", "admin", "sso:sem-arroba"):
            for configuracao in (self.LIGADO, dict(self.LIGADO, enabled="none")):
                with self.subTest(usuario=usuario, ligado=configuracao["enabled"]):
                    h = self.com_cookie(usuario, configuracao)
                    self.assertTrue(h.check_auth())
                    self.assertEqual(h.authenticated_user, usuario)

    def test_the_prefix_is_the_one_the_session_is_issued_with(self):
        self.assertEqual(sso.PREFIXO_DA_SESSAO_FEDERADA, "sso:")

    def test_a_local_user_cannot_be_saved_under_a_name_read_as_federated(self):
        """Salvo, esse nome era recusado em todo pedido depois de um login certo."""
        salvos = []
        self.config.update_auth_credentials = lambda usuario, senha: salvos.append(usuario) or True
        h = manipulador(self.config)
        with unittest.mock.patch.object(sessao, "invalidar_sessoes"):
            self.assertFalse(h.salvar_credenciais("sso:ana@empresa.exemplo", SENHA))
            self.assertEqual(salvos, [])
            for nome in ("operador", "sso:sem-arroba"):
                self.assertTrue(h.salvar_credenciais(nome, SENHA))
        self.assertEqual(salvos, ["operador", "sso:sem-arroba"])


class TestSubAmarraOsDoisDocumentos(unittest.TestCase):
    VERIFICADO = {"email": "Pessoa@Exemplo.com", "email_verified": True}

    def test_the_same_sub_on_both_sides_gives_the_e_mail(self):
        self.assertEqual(
            sso.email_do_userinfo(dict(self.VERIFICADO, sub="abc-123"), {"sub": "abc-123"}),
            "pessoa@exemplo.com",
        )

    def test_a_sub_missing_on_either_side_ties_nothing(self):
        casos = (
            ({}, {}),
            ({"sub": None}, {"sub": None}),
            ({"sub": ""}, {"sub": ""}),
            ({"sub": "abc-123"}, {}),
            ({}, {"sub": "abc-123"}),
            ({"sub": None}, {"sub": "None"}),
        )
        for no_userinfo, no_token in casos:
            with self.subTest(userinfo=no_userinfo, id_token=no_token):
                with self.assertRaises(sso.FalhaDeSSO):
                    sso.email_do_userinfo(dict(self.VERIFICADO, **no_userinfo), dict(no_token))

    def test_a_sub_that_names_nobody_ties_nothing_either(self):
        """Igual dos dois lados, e ainda assim não é a identidade de ninguém."""
        for valor in (False, True, [], {}, [1], " ", "\t"):
            with self.subTest(sub=valor):
                with self.assertRaises(sso.FalhaDeSSO):
                    sso.email_do_userinfo(dict(self.VERIFICADO, sub=valor), {"sub": valor})

    def test_a_numeric_sub_is_still_a_sub(self):
        for no_userinfo, no_token in ((123, 123), (123, "123"), (0, 0)):
            with self.subTest(userinfo=no_userinfo, id_token=no_token):
                self.assertEqual(
                    sso.email_do_userinfo(dict(self.VERIFICADO, sub=no_userinfo), {"sub": no_token}),
                    "pessoa@exemplo.com",
                )

    def test_a_different_sub_is_still_refused(self):
        with self.assertRaises(sso.FalhaDeSSO):
            sso.email_do_userinfo(dict(self.VERIFICADO, sub="abc-123"), {"sub": "abc-124"})


if __name__ == "__main__":
    unittest.main()
