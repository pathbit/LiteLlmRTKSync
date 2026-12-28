"""Only catalog keys and server-issued tokens belong in response cookies."""

import io
import unittest
from http.cookies import SimpleCookie
from unittest.mock import Mock, patch
from urllib.parse import urlencode

from litellm_rtksync import protecao, sessao, sso
from litellm_rtksync.i18n import DEFAULT_LANGUAGE, LANGUAGES, normalize_language
from litellm_rtksync.web import DashboardHandler


class CookieHeaders(unittest.TestCase):
    def test_only_cookie_safe_values_reach_the_header(self):
        for emit in (sessao.cabecalho_para_gravar, sessao.cabecalho_para_gravar_estado, sessao.language_cookie_header):
            for value in ("a\r", "a\n", "a\x00", "a;b", 'a"b', "a,b", "a b", "a%0d"):
                with self.subTest(emit=emit.__name__, value=value), self.assertRaises(ValueError):
                    emit(value)
        with self.assertRaises(ValueError):
            sessao.language_cookie_header("not-a-catalog-key")

    def test_signed_values_keep_their_padding_and_cookie_flags(self):
        for user in ("a", "ab", "abc", "one|two", "Ren\u00e9"):
            token = sessao.emitir(user)
            header = sessao.cabecalho_para_gravar(token, True)
            self.assertEqual(sessao.ler_do_cabecalho(header), token)
            self.assertEqual(sessao.usuario_da_sessao(token), user)
            cookie, = SimpleCookie(header).values()
            self.assertEqual(cookie.value, token)
            self.assertEqual(cookie["samesite"], "Strict")
            self.assertTrue(cookie["secure"] and cookie["httponly"])

    def test_query_and_form_use_catalog_keys_only(self):
        h = DashboardHandler.__new__(DashboardHandler)
        h.settings = None
        h.headers = {}
        h.wfile = io.BytesIO()
        h.send_response = Mock()
        h.send_header = Mock()
        h.end_headers = Mock()
        h.eh_conexao_segura = lambda: True
        for raw, expected in (("PT_br", "pt"), ("es-AR", "es"), ("en\r\n", "en"),
                              ("pt;other", DEFAULT_LANGUAGE), ("x\n", DEFAULT_LANGUAGE)):
            canonical = next(key for key in LANGUAGES if key == expected)
            self.assertIs(normalize_language(raw), canonical)
            h.path = "/login?" + urlencode({"lang": raw})
            for send in (lambda: h.respond_html(b""), lambda code=raw: h.handle_language({"lang": [code]})):
                h.send_header.reset_mock()
                send()
                header, = [value for name, value in (call.args for call in h.send_header.call_args_list)
                           if name == "Set-Cookie"]
                self.assertNotRegex(header, r"[\r\n]")
                cookie, = SimpleCookie(header).values()
                self.assertEqual((cookie.key, cookie.value), ("rtksync_lang", canonical))
                self.assertEqual(cookie["samesite"], "Lax")
                self.assertEqual(cookie["max-age"], "31536000")
                self.assertTrue(cookie["secure"])
                self.assertFalse(cookie["httponly"])

    def test_login_binds_the_session_to_the_verified_server_account(self):
        h = DashboardHandler.__new__(DashboardHandler)
        h.settings = Mock()
        h.settings.verify_credentials.return_value = True
        h.settings.get_local_user.return_value = "operator"
        h.headers = {"X-Forwarded-Proto": "https"}
        h.path = "/login"
        h.send_response = Mock()
        h.send_header = Mock()
        h.end_headers = Mock()
        h.serve_login_page = Mock()
        h.resolve_language = lambda: "en"
        h.prefs_path = lambda: ""
        h.sso_base_dir = lambda: ""
        address = "192.0.2.219"
        h.endereco_do_cliente = lambda: address
        self.addCleanup(protecao.limpa_apos_sucesso, address)
        with patch.object(sso, "carregar"):
            for name, recovery in (("operator", False), ("admin", True), ("old-account", False)):
                body = urlencode({"usuario": name, "senha": "fixture"})
                h.le_o_corpo = Mock(return_value=body.encode())
                h.settings.is_recovery_credential.return_value = recovery
                h.send_header.reset_mock()
                h.handle_login()
                headers = [value for key, value in (call.args for call in h.send_header.call_args_list)
                           if key == "Set-Cookie"]
                if name == "old-account":
                    self.assertEqual(headers, [])
                    h.serve_login_page.assert_called_once()
                else:
                    header, = headers
                    opened = sessao.ler_sessao(sessao.ler_do_cabecalho(header))
                    self.assertEqual((opened.usuario, opened.recuperacao), (name, recovery))
