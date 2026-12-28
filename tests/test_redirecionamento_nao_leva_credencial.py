"""Uma credencial só vai ao endereço configurado, nunca ao destino de um 3xx.

O `urllib` reenvia os cabeçalhos da requisição ao destino de um
redirecionamento, o `Authorization` inclusive. A conferência de credencial
(chave do provedor) e o single sign-on (segredo do cliente, access_token)
mandavam a credencial num cabeçalho comum: bastava o endereço responder 302
para ela chegar a um host que ninguém configurou.

Agora a chave do provedor vai num cabeçalho que o `urllib` não repassa, e a
resposta que veio de outro endereço não prova nada sobre ela; o single sign-on
não segue redirecionamento quando leva credencial, nem para endereço sem TLS.

Os dois servidores daqui são de verdade, em loopback: o primeiro redireciona,
o segundo anota o que recebeu. Nada é simulado no caminho da requisição.
"""

import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from litellm_rtksync import credential_check, sso

CHAVE_FALSA = "sk-FAKE-provedor-0000000000"
SEGREDO_FALSO = "Basic RkFLRS1jbGllbnRlOkZBS0Utc2VncmVkbw=="


class _Servidor:
    """Servidor HTTP em loopback que anota cada requisição e responde o combinado."""

    def __init__(self, status=200, destino="", corpo=b"{}"):
        self.recebidas = []
        dono = self

        class Manipulador(BaseHTTPRequestHandler):
            def _responde(self):
                tamanho = int(self.headers.get("Content-Length") or 0)
                if tamanho:
                    self.rfile.read(tamanho)
                dono.recebidas.append({
                    "metodo": self.command,
                    "caminho": self.path,
                    "authorization": self.headers.get("Authorization"),
                    "cabecalhos": " ".join(f"{nome}: {valor}" for nome, valor in self.headers.items()),
                })
                # Um status que é função responde conforme o pedido que chegou.
                self.send_response(dono.status(self) if callable(dono.status) else dono.status)
                if dono.destino:
                    self.send_header("Location", dono.destino)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(dono.corpo)))
                self.end_headers()
                self.wfile.write(dono.corpo)

            do_GET = do_POST = _responde

            def log_message(self, *args):
                pass

        self.status, self.destino, self.corpo = status, destino, corpo
        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Manipulador)
        self.base = f"http://127.0.0.1:{self.http.server_address[1]}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def fecha(self):
        self.http.shutdown()
        self.http.server_close()


class _ComDoisServidores(unittest.TestCase):
    def setUp(self):
        self.outro = _Servidor(corpo=json.dumps({"quem": "outro host"}).encode())
        self.configurado = _Servidor(status=302, destino=self.outro.base + "/captura")
        self.addCleanup(self.outro.fecha)
        self.addCleanup(self.configurado.fecha)


class TestConferenciaDeCredencial(_ComDoisServidores):
    def confere(self, provedor="provedor-da-casa"):
        return credential_check.check_api_key(
            provedor, CHAVE_FALSA, base_url=self.configurado.base + "/v1", timeout=5
        )

    def test_the_key_goes_to_the_configured_address_and_to_nobody_else(self):
        # "anthropic" manda a chave em x-api-key, "gemini" em x-goog-api-key e
        # os demais em Authorization: nenhum dos três pode acompanhar o 3xx.
        for provedor in ("provedor-da-casa", "anthropic", "gemini"):
            with self.subTest(provedor=provedor):
                self.configurado.recebidas.clear()
                self.outro.recebidas.clear()
                resultado = self.confere(provedor)

                self.assertEqual(len(self.configurado.recebidas), 1)
                self.assertIn(CHAVE_FALSA, self.configurado.recebidas[0]["cabecalhos"])
                for pedido in self.outro.recebidas:
                    self.assertNotIn(CHAVE_FALSA, pedido["cabecalhos"], "a chave seguiu o redirecionamento")
                self.assertEqual(resultado.state, credential_check.STATE_UNREACHABLE)
                self.assertEqual(resultado.detail, credential_check.REDIRECTED_DETAIL)

    def test_what_another_address_answers_never_judges_the_key(self):
        for status_do_outro in (200, 401, 429):
            for status in (301, 302, 303, 307, 308):
                with self.subTest(status=status, outro=status_do_outro):
                    self.configurado.status, self.outro.status = status, status_do_outro
                    self.assertEqual(self.confere().state, credential_check.STATE_UNREACHABLE)

    def test_a_redirect_that_comes_back_to_the_configured_address_does_not_judge_the_key(self):
        """Ida e volta: o segundo pedido ao endereço configurado já chega sem a chave."""
        self.outro.status, self.outro.destino = 302, self.configurado.base + "/v1/models"
        for sem_a_chave in (200, 401):
            with self.subTest(sem_a_chave=sem_a_chave):
                self.configurado.recebidas.clear()
                self.configurado.status = (
                    lambda pedido, sem_a_chave=sem_a_chave: 302 if pedido.headers.get("Authorization") else sem_a_chave
                )
                resultado = self.confere()

                self.assertEqual(len(self.configurado.recebidas), 2, "a volta chegou ao endereço configurado")
                self.assertIsNone(self.configurado.recebidas[1]["authorization"])
                self.assertEqual(resultado.state, credential_check.STATE_UNREACHABLE)
                self.assertEqual(resultado.detail, credential_check.REDIRECTED_DETAIL)

    def test_an_answer_an_injected_sender_brings_from_another_address_does_not_judge_the_key(self):
        """O `opener` injetado não é o `urllib`: ali só o endereço da resposta diz que ela veio de outro lugar."""
        class RespostaDeOutroEndereco:
            status = 200

            def geturl(self):
                return "http://outro.invalid/v1/models"

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        resultado = credential_check.check_api_key(
            "provedor-da-casa", CHAVE_FALSA, base_url="http://configurado.invalid/v1",
            opener=lambda pedido, timeout=None: RespostaDeOutroEndereco(),
        )
        self.assertEqual(resultado.state, credential_check.STATE_UNREACHABLE)
        self.assertEqual(resultado.detail, credential_check.REDIRECTED_DETAIL)

    def test_a_redirect_that_is_not_followed_does_not_prove_the_key_either(self):
        """Um POST não acompanha 307/308: o `urllib` devolve o próprio 3xx."""
        self.configurado.status = 307
        resultado = credential_check._execute(
            credential_check.urllib.request.Request(
                self.configurado.base + "/v1/chat/completions", data=b"{}", method="POST"
            ),
            timeout=5,
        )
        self.assertEqual(resultado.state, credential_check.STATE_UNREACHABLE)
        self.assertEqual(resultado.detail, "HTTP 307")
        self.assertEqual(self.outro.recebidas, [])

    def test_an_answer_without_redirect_is_still_judged(self):
        self.configurado.destino = ""
        for status, estado in ((200, credential_check.STATE_VALID), (401, credential_check.STATE_INVALID),
                               (429, credential_check.STATE_RATE_LIMITED)):
            with self.subTest(status=status):
                self.configurado.status = status
                self.assertEqual(self.confere().state, estado)


class TestSingleSignOn(_ComDoisServidores):
    def setUp(self):
        super().setUp()
        origins = mock.patch.dict(os.environ, {"OIDC_PRIVATE_ORIGINS": f"{self.configurado.base},{self.outro.base}"})
        origins.start()
        self.addCleanup(origins.stop)

    def test_the_client_secret_does_not_follow_a_redirect(self):
        with self.assertRaises(sso.FalhaDeSSO) as falha:
            sso._pedir(
                self.configurado.base + "/token",
                b"grant_type=authorization_code&code=FAKE",
                {"Authorization": SEGREDO_FALSO, "Content-Type": "application/x-www-form-urlencoded"},
                timeout=5,
            )

        self.assertIn("redirecionou (HTTP 302)", str(falha.exception))
        self.assertNotIn(SEGREDO_FALSO, str(falha.exception))
        self.assertEqual(len(self.configurado.recebidas), 1)
        self.assertEqual(self.outro.recebidas, [], "o segredo do cliente seguiu o redirecionamento")

    def test_the_access_token_does_not_follow_a_redirect(self):
        with self.assertRaises(sso.FalhaDeSSO):
            sso._pedir(
                self.configurado.base + "/userinfo",
                cabecalhos={"Authorization": "Bearer FAKE-access-token"},
                timeout=5,
            )
        self.assertEqual(self.outro.recebidas, [], "o access_token seguiu o redirecionamento")

    def test_a_redirect_to_an_address_without_tls_is_not_followed(self):
        self.configurado.destino = "http://provedor.invalid/.well-known/openid-configuration"
        with self.assertRaises(sso.FalhaDeSSO) as falha:
            sso._pedir(self.configurado.base + "/.well-known/openid-configuration", timeout=5)
        self.assertIn("redirecionou (HTTP 302)", str(falha.exception))

    def test_a_document_behind_a_safe_redirect_is_still_read(self):
        """Sem credencial e com destino seguro, o redirecionamento continua valendo."""
        documento = sso._pedir(self.configurado.base + "/.well-known/openid-configuration", timeout=5)
        self.assertEqual(documento, {"quem": "outro host"})
        self.assertIsNone(self.outro.recebidas[0]["authorization"])


if __name__ == "__main__":
    unittest.main()
