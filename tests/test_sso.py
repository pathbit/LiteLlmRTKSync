"""Acesso federado: o caminho feliz e, sobretudo, os caminhos ruins.

Um fluxo de SSO testado só no caminho feliz não está testado. O que derruba um
painel não é o login que funciona — é o `state` que não foi conferido, o `code`
reapresentado, a asserção fora do prazo, a audiência de outro serviço e o
`redirect_uri` derivado do cabeçalho `Host`. Cada uma dessas cinco tem aqui um
teste com entrada ruim.

Sem rede e sem mock: o provedor de identidade é um servidor de verdade no
loopback, e o painel fala com ele por HTTP real. É por isso que
`sso._transporte_seguro` aceita `http://` em `127.0.0.1` e exige TLS em
qualquer outro lugar — um provedor de teste no loopback nunca põe um byte na
rede, e um endereço externo sem TLS entregaria o `code` a quem estiver no
caminho.

O que NÃO é exercitado aqui, e por quê: a validação da asserção SAML
(assinatura XML, `Audience`, `NotOnOrAfter`, defesa contra XML Signature
Wrapping) é feita pela `python3-saml`, que não está instalada nesta imagem. O
que é NOSSO no SAML — o conjunto de pendentes que dá sentido ao `InResponseTo`,
o cache de repetição, a montagem da AuthnRequest a partir de `sso.base_url` e o
dicionário de configuração da biblioteca — está testado logo abaixo.
"""

import base64
import hashlib
import json
import os
import re
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from litellm_rtksync import protection, session, sso
from litellm_rtksync.config import Settings
from litellm_rtksync.render import render_dashboard, render_login_page
from litellm_rtksync.web import DashboardHandler, start_web

# Example URLs for the cases that do not start a server.
BASE = "http://127.0.0.1:19391"
ISSUER = "http://127.0.0.1:19392"
CLIENT_ID = "cliente-do-painel"
SECRET = "segredo-do-cliente-que-nunca-volta-para-a-tela"
EMAIL = "chefe@empresa.com"


# ---------------------------------------------------------------------------
# O provedor de identidade de mentira
# ---------------------------------------------------------------------------

def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def build_id_token(payload: dict) -> str:
    """JWT com assinatura de enfeite.

    A assinatura NÃO é verificada por este painel, e isso é escolha declarada:
    o token chega pelo canal direto ao `token_endpoint`, sobre TLS e com o
    cliente autenticado (OIDC Core 3.1.3.7, item 6). Um JWT de mentira aqui
    prova justamente que o resto das conferências é que faz o trabalho.
    """
    header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode("utf-8"))
    body = _b64url(json.dumps(payload).encode("utf-8"))
    return f"{header}.{body}.{_b64url(b'assinatura-de-enfeite')}"


class FakeProviderServer(BaseHTTPRequestHandler):
    """Cada teste ajusta estes atributos de classe antes de exercitar o fluxo."""

    nonce = ""
    sub = "identificador-estavel"
    email = EMAIL
    email_verified = True
    userinfo_sub = None          # None = igual ao do id_token
    audience = CLIENT_ID
    issuer_url = ISSUER
    expiry = 300                  # segundos até o `exp`
    iat_offset = 0               # segundos de desvio do `iat`
    required_redirect_uri = ""
    used_codes: set = set()
    last_redirect_uri = ""
    last_code_verifier = ""

    protocol_version = "HTTP/1.1"

    @classmethod
    def reset_state(cls, issuer_url, base_url):
        cls.nonce = ""
        cls.sub = "identificador-estavel"
        cls.email = EMAIL
        cls.email_verified = True
        cls.userinfo_sub = None
        cls.audience = CLIENT_ID
        cls.issuer_url = issuer_url
        cls.expiry = 300
        cls.iat_offset = 0
        cls.required_redirect_uri = f"{base_url}/sso/oidc/callback"
        cls.used_codes = set()
        cls.last_redirect_uri = ""
        cls.last_code_verifier = ""

    def log_message(self, *args):
        return

    def respond(self, payload: dict, status: int = 200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        # Endereço diferente servindo o MESMO documento: é assim que se monta a
        # confusão entre provedores. O documento continua declarando o emissor
        # de sempre, e é a divergência entre os dois que tem de ser recusada --
        # um 404 aqui reprovaria pelo motivo errado.
        if path == "/outro/.well-known/openid-configuration":
            path = "/.well-known/openid-configuration"
        if path == "/.well-known/openid-configuration":
            issuer_url = f"http://127.0.0.1:{self.server.server_port}"
            self.respond({
                "issuer": issuer_url,
                "authorization_endpoint": issuer_url + "/authorize",
                "token_endpoint": issuer_url + "/token",
                "userinfo_endpoint": issuer_url + "/userinfo",
                "code_challenge_methods_supported": ["S256"],
            })
            return
        if path == "/userinfo":
            if not self.headers.get("Authorization", "").startswith("Bearer "):
                self.respond({"error": "sem access token"}, 401)
                return
            sub = self.sub if self.userinfo_sub is None else self.userinfo_sub
            self.respond({
                "sub": sub,
                "email": type(self).email,
                "email_verified": type(self).email_verified,
            })
            return
        self.respond({"error": "rota inexistente"}, 404)

    def do_POST(self):
        if urllib.parse.urlparse(self.path).path != "/token":
            self.respond({"error": "rota inexistente"}, 404)
            return
        size = int(self.headers.get("Content-Length") or 0)
        fields = urllib.parse.parse_qs(self.rfile.read(size).decode("utf-8"))
        code = (fields.get("code") or [""])[0]
        redirect_uri = (fields.get("redirect_uri") or [""])[0]
        type(self).last_redirect_uri = redirect_uri
        type(self).last_code_verifier = (fields.get("code_verifier") or [""])[0]

        # Um provedor de verdade invalida o `code` na primeira troca.
        if code in type(self).used_codes:
            self.respond({"error": "invalid_grant"}, 400)
            return
        type(self).used_codes.add(code)

        # E recusa uma troca cujo `redirect_uri` não é o combinado.
        if type(self).required_redirect_uri and redirect_uri != type(self).required_redirect_uri:
            self.respond({"error": "invalid_grant"}, 400)
            return

        now = int(time.time())
        self.respond({
            "access_token": "token-de-acesso",
            "token_type": "Bearer",
            "id_token": build_id_token({
                "iss": type(self).issuer_url,
                "aud": type(self).audience,
                "sub": type(self).sub,
                "exp": now + type(self).expiry,
                "iat": now + type(self).iat_offset,
                "nonce": type(self).nonce,
                "email": type(self).email,
                "email_verified": type(self).email_verified,
            }),
        })


class FakeProxyHttpClient:
    """O painel precisa de um motor; o teste é do SSO, não do gateway."""

    def health(self):
        return True

    def list_keys(self):
        return []

    def list_teams(self):
        return []

    def list_models(self):
        return []


class FakeEngine:
    def __init__(self):
        self.client = FakeProxyHttpClient()

    def sync_all(self):
        return {"details": []}


# ---------------------------------------------------------------------------
# Partes que não precisam de servidor
# ---------------------------------------------------------------------------

class StateCookie(unittest.TestCase):
    """O estado da ida viaja num cookie assinado com o segredo do processo."""

    def test_what_left_comes_back_unchanged(self):
        value = session.issue_sso_state("s", "n", "v")
        self.assertEqual(
            session.read_sso_state(value),
            {"state": "s", "nonce": "n", "verifier": "v"},
        )

    def test_a_tampered_cookie_is_rejected(self):
        value = session.issue_sso_state("s", "n", "v")
        body, signature = value.rsplit(".", 1)
        # O separador é "|": os três valores nascem de `secrets.token_urlsafe`,
        # que nunca o produz, então ele não aparece dentro de campo nenhum.
        forged_cookie = "|".join(["outro", "n", "v", str(int(time.time()) + 60)])
        tampered = base64.urlsafe_b64encode(forged_cookie.encode()).decode() + "." + signature
        self.assertIsNone(session.read_sso_state(tampered))

    def test_out_of_date_is_rejected(self):
        value = session.issue_sso_state("s", "n", "v", now=1000)
        self.assertIsNone(
            session.read_sso_state(value, now=1000 + session.STATE_TTL_SECONDS + 1)
        )

    def test_state_cookie_is_not_strict(self):
        """Strict não é enviado na volta cross-site: o login falharia em silêncio."""
        header = session.set_state_cookie_header("x")
        self.assertIn("SameSite=Lax", header)
        self.assertIn("HttpOnly", header)
        self.assertIn("Path=/sso/", header)

    def test_clearing_uses_the_same_path_as_setting(self):
        """Path diferente não casa, e o cookie sobreviveria ao consumo."""
        self.assertIn("Path=/sso/", session.clear_state_cookie_header())


class KeyProof(unittest.TestCase):
    def test_challenge_is_unpadded_sha256_of_verifier(self):
        verifier = "verificador-qualquer"
        expected_value = base64.urlsafe_b64encode(
            hashlib.sha256(verifier.encode()).digest()
        ).decode().rstrip("=")
        self.assertEqual(sso.challenge_for(verifier), expected_value)
        self.assertNotIn("=", sso.challenge_for(verifier))


class AllowlistMembers(unittest.TestCase):
    def config(self, domains=(), emails=()):
        return sso.SSOConfig(domains=domains, emails=emails)

    def test_exact_address_gets_in(self):
        self.assertTrue(sso.email_allowed(EMAIL, self.config(emails=(EMAIL,))))

    def test_whole_domain_gets_in(self):
        self.assertTrue(sso.email_allowed(EMAIL, self.config(domains=("empresa.com",))))

    def test_outsiders_do_not_get_in(self):
        config = self.config(domains=("empresa.com",))
        self.assertFalse(sso.email_allowed("estranho@outra.com", config))

    def test_empty_list_lets_no_one_in(self):
        """Lista vazia não é "sem filtro": é o painel recusando ligar o SSO."""
        self.assertFalse(sso.email_allowed(EMAIL, self.config()))

    def test_config_with_empty_list_does_not_enable(self):
        config = sso.SSOConfig(
            provider="oidc", base_url=BASE, issuer=ISSUER,
            client_id=CLIENT_ID, has_secret=True,
        )
        self.assertFalse(config.is_on())


class IdTokenVerification(unittest.TestCase):
    """A lista fechada de conferências do corpo do id_token."""

    def setUp(self):
        self.config = sso.SSOConfig(
            provider="oidc", base_url=BASE, issuer=ISSUER, client_id=CLIENT_ID,
            domains=("empresa.com",), has_secret=True,
        )
        self.now = 1_700_000_000

    def payload(self, **swap):
        base = {
            "iss": ISSUER, "aud": CLIENT_ID, "sub": "s",
            "exp": self.now + 300, "iat": self.now, "nonce": "o-nonce",
        }
        base.update(swap)
        return base

    def test_the_happy_path_passes(self):
        sso.verify_id_token(self.payload(), self.config, "o-nonce", now=self.now)

    def test_different_issuer_is_refused(self):
        with self.assertRaises(sso.SSOFailure):
            sso.verify_id_token(
                self.payload(iss="https://outro-provedor.invalid"),
                self.config, "o-nonce", now=self.now,
            )

    def test_wrong_audience_is_refused(self):
        """Um token legítimo emitido para OUTRO serviço não vale aqui."""
        with self.assertRaises(sso.SSOFailure):
            sso.verify_id_token(
                self.payload(aud="outro-cliente"), self.config, "o-nonce", now=self.now
            )

    def test_many_audiences_without_our_azp_are_refused(self):
        with self.assertRaises(sso.SSOFailure):
            sso.verify_id_token(
                self.payload(aud=[CLIENT_ID, "outro"], azp="outro"),
                self.config, "o-nonce", now=self.now,
            )

    def test_out_of_date_token_is_refused(self):
        with self.assertRaises(sso.SSOFailure):
            sso.verify_id_token(
                self.payload(exp=self.now - 1), self.config, "o-nonce", now=self.now
            )

    def test_iat_outside_skew_is_refused(self):
        with self.assertRaises(sso.SSOFailure):
            sso.verify_id_token(
                self.payload(iat=self.now - sso.CLOCK_SKEW - 60),
                self.config, "o-nonce", now=self.now,
            )

    def test_nonce_from_another_attempt_is_refused(self):
        with self.assertRaises(sso.SSOFailure):
            sso.verify_id_token(
                self.payload(nonce="de-outra-ida"), self.config, "o-nonce", now=self.now
            )

    def test_accented_state_does_not_break_comparison(self):
        """`hmac.compare_digest` levanta TypeError com str fora de ASCII.

        O `state` da query é escolhido por quem chama: sem comparar bytes, um
        valor hostil viraria erro 500 em vez de recusa.
        """
        self.assertFalse(sso.same_text("ação", "outro"))


class SingleUseState(unittest.TestCase):
    def setUp(self):
        sso.forget_flow_state()

    def test_same_state_is_valid_only_once(self):
        self.assertFalse(sso.state_already_used("abc"))
        self.assertTrue(sso.state_already_used("abc"))


class SamlPending(unittest.TestCase):
    """O conjunto de pendentes é o que dá sentido ao `InResponseTo`."""

    def setUp(self):
        sso.forget_flow_state()

    def test_registered_entry_is_consumed_only_once(self):
        sso.register_pending("_abc")
        self.assertTrue(sso.consume_pending("_abc"))
        self.assertFalse(sso.consume_pending("_abc"))

    def test_unregistered_id_fails(self):
        self.assertFalse(sso.consume_pending("_inventado"))

    def test_stale_pending_entry_fails(self):
        sso.register_pending("_velho", now=1000)
        self.assertFalse(
            sso.consume_pending("_velho", now=1000 + sso.PENDING_TTL + 1)
        )

    def test_set_is_capped_and_drops_the_oldest(self):
        """A rota é pública: sem teto, ela vira consumo de memória ilimitado."""
        for number in range(sso.PENDING_LIMIT + 10):
            sso.register_pending(f"_{number}", now=1000 + number)
        self.assertLessEqual(len(sso._pending), sso.PENDING_LIMIT)
        self.assertFalse(sso.consume_pending("_0", now=1000))

    def test_same_assertion_is_not_valid_twice(self):
        self.assertFalse(sso.assertion_already_used("id-da-assercao"))
        self.assertTrue(sso.assertion_already_used("id-da-assercao"))

    def test_response_without_in_response_to_is_refused(self):
        """Fluxo iniciado pelo IdP é o vetor clássico de CSRF de login."""
        xml = b'<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol"/>'
        with self.assertRaises(sso.SSOFailure):
            sso.in_response_to(base64.b64encode(xml).decode())

    def test_in_response_to_is_read_from_the_response(self):
        xml = b'<samlp:Response InResponseTo="_pendente-1"/>'
        self.assertEqual(sso.in_response_to(base64.b64encode(xml).decode()), "_pendente-1")


class SamlUrls(unittest.TestCase):
    """Tudo sai de `sso.base_url`, e nada do cabeçalho `Host`."""

    def setUp(self):
        self.config = sso.SSOConfig(
            provider="saml", base_url="https://painel.exemplo.com",
            idp_entity_id="https://idp.exemplo.com/metadata",
            idp_sso_url="https://idp.exemplo.com/sso",
            idp_cert="MIIC-de-mentira", domains=("empresa.com",),
        )

    def test_authn_request_points_to_configured_acs(self):
        xml = sso.build_authn_request(self.config, "_id", now=1_700_000_000)
        self.assertIn('AssertionConsumerServiceURL="https://painel.exemplo.com/sso/saml/acs"', xml)
        self.assertIn('Destination="https://idp.exemplo.com/sso"', xml)
        self.assertIn("<saml:Issuer>https://painel.exemplo.com/sso/saml/metadata</saml:Issuer>", xml)

    def test_outbound_binding_is_redirect(self):
        """HTTP-POST binding bateria na CSP `form-action 'self'` e seria bloqueado."""
        xml = sso.build_authn_request(self.config, "_id", now=1_700_000_000)
        target = sso.saml_redirect_url(self.config, xml)
        self.assertTrue(target.startswith("https://idp.exemplo.com/sso?SAMLRequest="))
        param = urllib.parse.parse_qs(urllib.parse.urlsplit(target).query)["SAMLRequest"][0]
        recovered = zlib.decompress(base64.b64decode(param), -zlib.MAX_WBITS).decode("utf-8")
        self.assertEqual(recovered, xml)

    def test_library_gets_destination_from_config_not_request(self):
        """O default da `python3-saml` monta a URL do ACS a partir do `http_host`."""
        saml_settings = sso.library_settings(self.config)
        self.assertTrue(saml_settings["strict"])
        self.assertTrue(saml_settings["security"]["wantAssertionsSigned"])
        self.assertTrue(saml_settings["security"]["wantMessagesSigned"])
        self.assertTrue(saml_settings["security"]["rejectUnsolicitedResponsesWithInResponseTo"])
        self.assertEqual(
            saml_settings["sp"]["assertionConsumerService"]["url"],
            "https://painel.exemplo.com/sso/saml/acs",
        )
        data = sso.request_data(self.config, {"SAMLResponse": "x"})
        self.assertEqual(data["http_host"], "painel.exemplo.com")
        self.assertEqual(data["https"], "on")

    def test_port_travels_inside_host_not_in_its_own_field(self):
        """O campo separado, vazio, montava "https://host:/sso/saml/acs".

        Com dois-pontos e sem número — e a biblioteca recusava a própria
        asserção correta dizendo que o destino não batia. Encontrado na bancada,
        com asserção assinada de verdade; preso aqui para que o defeito não
        volte numa máquina onde a biblioteca nem está instalada.
        """
        with_port = sso.SSOConfig(base_url="http://127.0.0.1:9093")
        data = sso.request_data(with_port, {})
        self.assertEqual(data["http_host"], "127.0.0.1:9093")
        self.assertEqual(data["https"], "off")
        self.assertNotIn("server_port", data)

    def test_without_library_dashboard_refuses_instead_of_crashing(self):
        if sso.saml_available():
            self.skipTest("a biblioteca está instalada nesta máquina")
        with self.assertRaises(sso.SSOFailure):
            sso.process_saml_response(self.config, "qualquer-coisa", "_id")


class SecretStorage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, sso.SECRET_FILE)
        os.environ.pop(sso.SECRET_ENV_VAR, None)

    def tearDown(self):
        os.environ.pop(sso.SECRET_ENV_VAR, None)
        self.tmp.cleanup()

    def test_file_is_created_with_0600(self):
        self.assertTrue(sso.write_secret(self.path, SECRET))
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        self.assertEqual(sso.read_secret(self.path), (SECRET, False))

    def test_environment_beats_the_file(self):
        sso.write_secret(self.path, SECRET)
        os.environ[sso.SECRET_ENV_VAR] = "vindo-do-ambiente"
        self.assertEqual(sso.read_secret(self.path), ("vindo-do-ambiente", True))

    def test_without_any_secret_config_does_not_enable(self):
        config = sso.SSOConfig(
            provider="oidc", base_url=BASE, issuer=ISSUER, client_id=CLIENT_ID,
            domains=("empresa.com",), has_secret=False,
        )
        self.assertFalse(config.is_on())


class KillSwitch(unittest.TestCase):
    def tearDown(self):
        os.environ.pop(sso.KILL_SWITCH_ENV_VAR, None)

    def test_variable_beats_the_database(self):
        config = sso.SSOConfig(
            provider="oidc", base_url=BASE, issuer=ISSUER, client_id=CLIENT_ID,
            domains=("empresa.com",), has_secret=True,
        )
        self.assertTrue(config.is_on())
        config.disabled_in_env = True
        self.assertFalse(config.is_on())

    def test_variable_default_is_on(self):
        """`_flag` do config assume "1"; usá-lo aqui desligaria toda instalação."""
        os.environ.pop(sso.KILL_SWITCH_ENV_VAR, None)
        self.assertFalse(sso.disabled_by_environment())
        os.environ[sso.KILL_SWITCH_ENV_VAR] = "1"
        self.assertTrue(sso.disabled_by_environment())

    def test_constant_name_is_what_the_code_reads(self):
        """O literal em `os.environ.get` é o que a guarda do .env.example enxerga.

        Escrever o nome duas vezes só é aceitável enquanto as duas formas
        concordarem — e é isto que este teste cobra.
        """
        source = (
            __import__("pathlib").Path(sso.__file__).read_text(encoding="utf-8")
        )
        for name in (sso.KILL_SWITCH_ENV_VAR, sso.SECRET_ENV_VAR):
            self.assertIn(f'os.environ.get("{name}"', source)


class ScreenWithoutConfig(unittest.TestCase):
    """Sem configuração, a tela é exatamente a de hoje."""

    def test_login_page_gets_no_button(self):
        html = render_login_page("pt").decode("utf-8")
        self.assertNotIn("/sso/oidc/start", html)
        self.assertIn('action="/login"', html)

    def test_with_config_button_shows_next_to_form(self):
        config = sso.SSOConfig(
            provider="oidc", base_url=BASE, issuer=ISSUER, client_id=CLIENT_ID,
            domains=("empresa.com",), has_secret=True,
        )
        html = render_login_page("pt", sso=config).decode("utf-8")
        self.assertIn('href="/sso/oidc/start"', html)
        # O formulário de senha NÃO sai da tela em configuração nenhuma.
        self.assertIn('action="/login"', html)
        self.assertIn("127.0.0.1", html)

    def test_button_is_a_link_never_a_form(self):
        """A CSP declara `form-action 'self'`: um <form> para fora é bloqueado."""
        config = sso.SSOConfig(
            provider="oidc", base_url=BASE, issuer=ISSUER, client_id=CLIENT_ID,
            domains=("empresa.com",), has_secret=True,
        )
        html = render_login_page("pt", sso=config).decode("utf-8")
        self.assertNotIn('action="/sso/', html)


class HeaderButton(unittest.TestCase):
    def page(self):
        return render_dashboard(
            keys=[], models=[], model_states={}, findings=[], counters={},
            cron={"active": False},
            proxy={"url": "http://proxy:4000", "online": True, "latencyMs": 1},
            current_user="admin", is_default_password=False, refresh_margin=900,
            lang="pt",
        )

    def test_settings_comes_before_logout(self):
        """Sair é sempre o último controle da barra."""
        html = self.page()
        sso_position = html.find('data-bs-target="#modalSSO"')
        logout_position = html.find('action="/logout"')
        self.assertGreater(sso_position, 0, "o botão de configurações não está na barra")
        self.assertLess(sso_position, logout_position, "Sair tem de ser o último")

    def test_button_has_text_like_the_others(self):
        self.assertIn("Configurações", self.page())

    def test_modal_has_both_tabs(self):
        html = self.page()
        self.assertIn('id="oidcTab"', html)
        self.assertIn('id="samlTab"', html)


# ---------------------------------------------------------------------------
# O fluxo inteiro, por HTTP de verdade
# ---------------------------------------------------------------------------

class NoFollow(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class OidcFlow(unittest.TestCase):
    """Ida, volta e cada uma das formas de a volta estar errada."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.settings = Settings(
            litellm_url="http://proxy:4000",
            data_dir=cls.tmp.name,
            web_host="127.0.0.1",
            web_port=0,
            validate_credentials=False,
        )
        cls.recovery, _ = cls.settings.ensure_recovery_hash()

        cls.idp = ThreadingHTTPServer(("127.0.0.1", 0), FakeProviderServer)
        cls.idp.daemon_threads = True
        threading.Thread(target=cls.idp.serve_forever, daemon=True).start()

        cls.dashboard = start_web(cls.settings, FakeEngine())
        cls.base_url = f"http://127.0.0.1:{cls.dashboard.server_port}"
        cls.issuer_url = f"http://127.0.0.1:{cls.idp.server_port}"
        time.sleep(0.4)

    @classmethod
    def tearDownClass(cls):
        scheduler = getattr(cls.dashboard, "cron_scheduler", None)
        if scheduler is not None:
            scheduler.stop()
        cls.dashboard.shutdown()
        cls.dashboard.server_close()
        cls.idp.shutdown()
        cls.idp.server_close()
        DashboardHandler.last_cycle = {}
        DashboardHandler.cron_scheduler = None
        cls.tmp.cleanup()

    def setUp(self):
        FakeProviderServer.reset_state(self.issuer_url, self.base_url)
        sso.forget_discoveries()
        sso.forget_flow_state()
        # O teto por janela é de dez tentativas por endereço, e todo este
        # arquivo bate do mesmo 127.0.0.1: sem zerar, os últimos casos receberiam
        # 429 e o resto da suíte junto.
        protection.clear_after_success("127.0.0.1")
        protection.clear_after_success(protection.sso_key("127.0.0.1"))
        os.environ.pop(sso.KILL_SWITCH_ENV_VAR, None)
        self.enable_sso()

    def tearDown(self):
        os.environ.pop(sso.KILL_SWITCH_ENV_VAR, None)
        protection.clear_after_success("127.0.0.1")
        protection.clear_after_success(protection.sso_key("127.0.0.1"))

    # -- auxiliares ---------------------------------------------------------

    def enable_sso(self, **swap):
        fields = {
            sso.KEY_PROVIDER: "oidc",
            sso.KEY_BASE_URL: self.base_url,
            sso.KEY_OIDC_ISSUER: self.issuer_url,
            sso.KEY_OIDC_CLIENT_ID: CLIENT_ID,
            sso.KEY_OIDC_SCOPES: sso.DEFAULT_SCOPES,
            sso.KEY_ALLOWED_DOMAINS: "empresa.com",
            sso.KEY_ALLOWED_EMAILS: "",
        }
        fields.update(swap)
        sso.save(self.settings.get_prefs_path(), fields)
        sso.write_secret(self.settings.get_sso_secret_path(), SECRET)

    def fetch(self, path, headers=None, follow=False):
        request = urllib.request.Request(self.base_url + path)
        for name, value in (headers or {}).items():
            request.add_header(name, value)
        opener = urllib.request.build_opener(
            *( [] if follow else [NoFollow] )
        )
        try:
            with opener.open(request, timeout=8) as response:
                return response.status, response.read().decode("utf-8"), response.headers
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode("utf-8"), error.headers

    def post(self, path, body=b"", headers=None):
        request = urllib.request.Request(self.base_url + path, data=body, method="POST")
        request.add_header("Content-Type", "application/x-www-form-urlencoded")
        for name, value in (headers or {}).items():
            request.add_header(name, value)
        opener = urllib.request.build_opener(NoFollow)
        try:
            with opener.open(request, timeout=8) as response:
                return response.status, response.headers
        except urllib.error.HTTPError as error:
            error.read()
            return error.code, error.headers

    def start_login(self):
        """Faz a ida e devolve (parametros da autorização, cookie de estado)."""
        status, _, headers = self.fetch("/sso/oidc/start")
        self.assertEqual(status, 302, "a ida ao provedor precisa ser um 302")
        target = headers.get("Location", "")
        params = urllib.parse.parse_qs(urllib.parse.urlsplit(target).query)
        cookie = headers.get("Set-Cookie", "").split(";")[0]
        FakeProviderServer.nonce = params["nonce"][0]
        return params, cookie

    def return_call(self, params, cookie, code="o-code", state=None, extra=""):
        query = urllib.parse.urlencode({
            "code": code,
            "state": params["state"][0] if state is None else state,
        })
        return self.fetch(
            f"/sso/oidc/callback?{query}{extra}", {"Cookie": cookie}
        )

    def session_from_cookie_header(self, headers):
        for value in headers.get_all("Set-Cookie") or []:
            if value.startswith(session.SESSION_COOKIE_NAME + "="):
                return value.split(";")[0].partition("=")[2]
        return ""

    # -- a ida --------------------------------------------------------------

    def test_outbound_request_uses_pkce_s256_never_plain(self):
        params, _ = self.start_login()
        self.assertEqual(params["code_challenge_method"], ["S256"])
        self.assertTrue(params["code_challenge"][0])
        self.assertEqual(params["client_id"], [CLIENT_ID])

    def test_redirect_uri_comes_from_config_not_host(self):
        """Derivar a URL de retorno do `Host` é a definição de redirect_uri aberto."""
        status, _, headers = self.fetch(
            "/sso/oidc/start", {"Host": "atacante"}
        )
        self.assertEqual(status, 302)
        target = headers.get("Location", "")
        params = urllib.parse.parse_qs(urllib.parse.urlsplit(target).query)
        self.assertEqual(params["redirect_uri"], [f"{self.base_url}/sso/oidc/callback"])
        self.assertNotIn("atacante", target)

    def test_outbound_sets_state_cookie_with_samesite_lax(self):
        _, _, headers = self.fetch("/sso/oidc/start")
        cookie = headers.get("Set-Cookie", "")
        self.assertIn(session.STATE_COOKIE_NAME, cookie)
        self.assertIn("SameSite=Lax", cookie)

    # -- o caminho feliz ----------------------------------------------------

    def test_return_issues_the_same_signed_cookie_as_the_form(self):
        params, cookie = self.start_login()
        status, body, headers = self.return_call(params, cookie)
        self.assertEqual(status, 200, "a volta NÃO pode ser 302: ver o pouso no render")
        self.assertIn('<meta http-equiv="refresh" content="0;url=/">', body)
        value = self.session_from_cookie_header(headers)
        self.assertTrue(value, "a volta precisa emitir o cookie de sessão")
        self.assertEqual(session.session_user(value), "sso:" + EMAIL)

    def test_and_that_cookie_opens_the_dashboard(self):
        params, cookie = self.start_login()
        _, _, headers = self.return_call(params, cookie)
        value = self.session_from_cookie_header(headers)
        status, body, _ = self.fetch(
            "/", {"Cookie": f"{session.SESSION_COOKIE_NAME}={value}", "Accept": "text/html"}
        )
        self.assertEqual(status, 200)
        self.assertIn("sso:" + EMAIL, body)

    def test_landing_is_root_and_no_param_becomes_target(self):
        """`next=` usado como destino é redirecionamento aberto autenticado."""
        params, cookie = self.start_login()
        _, body, _ = self.return_call(
            params, cookie, extra="&next=https%3A%2F%2Fatacante.invalid"
        )
        self.assertIn('content="0;url=/"', body)
        self.assertNotIn("atacante.invalid", body)

    # -- as voltas erradas --------------------------------------------------

    def refused(self, status, body, headers):
        """Toda recusa é igual: a tela de login, sem sessão e sem dizer o motivo."""
        self.assertEqual(status, 200)
        self.assertEqual(self.session_from_cookie_header(headers), "")
        self.assertIn('action="/login"', body)

    def test_swapped_state_is_refused(self):
        params, cookie = self.start_login()
        status, body, headers = self.return_call(params, cookie, state="state-do-atacante")
        self.refused(status, body, headers)

    def test_hostile_cookie_does_not_crash_the_callback(self):
        """O cabeçalho Cookie é decodificado em latin-1, e a rota é pública.

        Um byte acima de 0x7f na assinatura fazia `hmac.compare_digest` levantar
        TypeError — exceção não tratada com entrada escolhida pelo visitante.
        """
        status, body, headers = self.fetch(
            "/sso/oidc/callback?code=x&state=y",
            {"Cookie": f"{session.STATE_COOKIE_NAME}=YWJj.ÿþ"},
        )
        self.refused(status, body, headers)

    def test_return_without_state_cookie_is_refused(self):
        params, _ = self.start_login()
        status, body, headers = self.return_call(params, "")
        self.refused(status, body, headers)

    def test_reused_code_is_refused(self):
        """A segunda volta com o mesmo estado não vira uma segunda sessão."""
        params, cookie = self.start_login()
        _, _, first_page = self.return_call(params, cookie)
        self.assertTrue(self.session_from_cookie_header(first_page))
        status, body, second_page = self.return_call(params, cookie)
        self.refused(status, body, second_page)

    def test_code_already_spent_by_provider_is_refused(self):
        params, cookie = self.start_login()
        self.return_call(params, cookie, code="reaproveitado")
        sso.forget_flow_state()
        params2, cookie2 = self.start_login()
        status, body, headers = self.return_call(params2, cookie2, code="reaproveitado")
        self.refused(status, body, headers)

    def test_redirect_uri_other_than_agreed_is_refused(self):
        """O provedor recusa a troca, e o painel não inventa uma sessão."""
        FakeProviderServer.required_redirect_uri = "https://outro-endereco.invalid/callback"
        params, cookie = self.start_login()
        status, body, headers = self.return_call(params, cookie)
        self.refused(status, body, headers)
        self.assertEqual(FakeProviderServer.last_redirect_uri, f"{self.base_url}/sso/oidc/callback")

    def test_out_of_date_id_token_is_refused(self):
        FakeProviderServer.expiry = -10
        params, cookie = self.start_login()
        self.refused(*self.return_call(params, cookie))

    def test_audience_of_another_service_is_refused(self):
        FakeProviderServer.audience = "outro-servico"
        params, cookie = self.start_login()
        self.refused(*self.return_call(params, cookie))

    def test_issuer_other_than_configured_is_refused(self):
        FakeProviderServer.issuer_url = "https://provedor-hostil.invalid"
        params, cookie = self.start_login()
        self.refused(*self.return_call(params, cookie))

    def test_badly_skewed_clock_is_refused(self):
        FakeProviderServer.iat_offset = -(sso.CLOCK_SKEW + 120)
        params, cookie = self.start_login()
        self.refused(*self.return_call(params, cookie))

    def test_nonce_from_another_attempt_is_refused(self):
        params, cookie = self.start_login()
        FakeProviderServer.nonce = "nonce-de-outra-ida"
        self.refused(*self.return_call(params, cookie))

    def test_userinfo_sub_differing_from_id_token_is_refused(self):
        """OIDC Core 5.3.2: sem esta amarra o access_token não ancora ninguém."""
        FakeProviderServer.userinfo_sub = "outro-sujeito"
        params, cookie = self.start_login()
        self.refused(*self.return_call(params, cookie))

    def test_email_not_verified_is_refused(self):
        FakeProviderServer.email_verified = False
        params, cookie = self.start_login()
        self.refused(*self.return_call(params, cookie))

    def test_email_outside_allowlist_is_refused(self):
        FakeProviderServer.email = "estranho@outra-empresa.com"
        params, cookie = self.start_login()
        self.refused(*self.return_call(params, cookie))

    def test_every_refusal_says_the_same_thing(self):
        """Distinguir os motivos conta ao atacante em que ponto ele parou."""
        params, cookie = self.start_login()
        _, with_wrong_state, _ = self.return_call(params, cookie, state="errado")
        sso.forget_flow_state()
        FakeProviderServer.email = "estranho@outra-empresa.com"
        params, cookie = self.start_login()
        _, unlisted, _ = self.return_call(params, cookie)
        self.assertEqual(
            re.findall(r'role="alert".*?</div>', with_wrong_state, re.S),
            re.findall(r'role="alert".*?</div>', unlisted, re.S),
        )

    # -- desligar ------------------------------------------------------------

    def test_without_config_sso_routes_do_not_exist(self):
        sso.save(self.settings.get_prefs_path(), {sso.KEY_PROVIDER: ""})
        for route in ("/sso/oidc/start", "/sso/oidc/callback", "/sso/saml/start"):
            with self.subTest(route=route):
                status, _, _ = self.fetch(route)
                self.assertEqual(status, 404, f"{route} devia ser 404 com o SSO desligado")

    def test_kill_switch_beats_the_database(self):
        os.environ[sso.KILL_SWITCH_ENV_VAR] = "1"
        status, _, _ = self.fetch("/sso/oidc/start")
        self.assertEqual(status, 404)
        _, body, _ = self.fetch("/login", {"Accept": "text/html"})
        self.assertNotIn("/sso/oidc/start", body)

    def test_local_form_still_signs_in_with_sso_on(self):
        """Se o provedor cair, quem tem a senha entra do mesmo jeito."""
        body = urllib.parse.urlencode(
            {"username": "admin", "password": self.recovery}
        ).encode()
        status, headers = self.post("/login", body)
        self.assertEqual(status, 302)
        self.assertIn(session.SESSION_COOKIE_NAME, headers.get("Set-Cookie", ""))

    def test_non_html_port_stays_basic_auth(self):
        """curl, cron e monitoramento nunca passam por SSO."""
        credential = base64.b64encode(f"admin:{self.recovery}".encode()).decode()
        status, _, _ = self.fetch("/api/status", {"Authorization": "Basic " + credential})
        self.assertEqual(status, 200)

    def test_login_page_gains_the_provider_button(self):
        _, body, _ = self.fetch("/login", {"Accept": "text/html"})
        self.assertIn('href="/sso/oidc/start"', body)
        self.assertIn('action="/login"', body)

    # -- gravar a configuração ----------------------------------------------

    def local_session(self):
        body = urllib.parse.urlencode(
            {"username": "admin", "password": self.recovery}
        ).encode()
        _, headers = self.post("/login", body)
        value = self.session_from_cookie_header(headers)
        return {
            "Cookie": f"{session.SESSION_COOKIE_NAME}={value}",
            "Origin": self.base_url,
            "Sec-Fetch-Site": "same-origin",
        }

    def save_config(self, **fields):
        base = {
            "enabled": "oidc",
            "base_url": self.base_url,
            "issuer": self.issuer_url,
            "client_id": CLIENT_ID,
            "allowed_domains": "empresa.com",
            "allowed_emails": "",
            "username": "admin",
            "password": self.recovery,
        }
        base.update(fields)
        return self.post(
            "/actions/sso", urllib.parse.urlencode(base).encode(), self.local_session()
        )

    def test_saving_requires_current_local_password(self):
        """Sessão sequestrada não pode apontar o painel para um provedor hostil."""
        status, headers = self.save_config(
            password="senha-errada", issuer="https://provedor-hostil.invalid"
        )
        self.assertEqual(status, 303)
        self.assertIn("tone=danger", headers.get("Location", ""))
        config = sso.load(
            self.settings.get_prefs_path(), self.settings.get_sso_secret_path()
        )
        self.assertEqual(config.issuer, self.issuer_url, "a configuração não podia ter mudado")

    def test_writing_without_session_fails(self):
        status, _ = self.post(
            "/actions/sso",
            urllib.parse.urlencode({"enabled": "oidc"}).encode(),
            {"Accept": "text/html"},
        )
        self.assertEqual(status, 302, "sem sessão, vai para o formulário")

    def test_empty_list_refuses_to_enable(self):
        status, headers = self.save_config(allowed_domains="", allowed_emails="")
        self.assertEqual(status, 303)
        self.assertIn("tone=danger", headers.get("Location", ""))

    def test_saving_blank_secret_keeps_the_previous_one(self):
        """O campo nunca reexibe o valor; apagá-lo por isso desligaria o SSO."""
        self.save_config(client_secret="")
        self.assertEqual(
            sso.read_secret(self.settings.get_sso_secret_path()), (SECRET, False)
        )
        config = sso.load(
            self.settings.get_prefs_path(), self.settings.get_sso_secret_path()
        )
        self.assertTrue(config.is_on())

    def test_secret_never_returns_to_the_screen(self):
        headers = self.local_session()
        headers["Accept"] = "text/html"
        _, body, _ = self.fetch("/", headers)
        self.assertNotIn(SECRET, body)
        self.assertIn("••••••••", body)

    def test_disabling_from_screen_asks_password_and_keeps_the_rest(self):
        status, headers = self.save_config(disable="1")
        self.assertEqual(status, 303)
        self.assertIn("tone=success", headers.get("Location", ""))
        config = sso.load(
            self.settings.get_prefs_path(), self.settings.get_sso_secret_path()
        )
        self.assertFalse(config.is_on())
        # O que estava configurado continua lá: religar não pede tudo de novo.
        self.assertEqual(config.issuer, self.issuer_url)

    def test_saml_without_library_is_refused_not_enabled(self):
        if sso.saml_available():
            self.skipTest("a biblioteca está instalada nesta máquina")
        status, headers = self.save_config(
            enabled="saml", idp_entity_id="https://idp.invalid/metadata",
            idp_sso_url="https://idp.invalid/sso", idp_cert="MIIC",
        )
        self.assertEqual(status, 303)
        self.assertIn("tone=danger", headers.get("Location", ""))

    # -- freio ---------------------------------------------------------------

    def test_public_sso_routes_share_the_login_cap(self):
        for _ in range(protection.ATTEMPTS_PER_WINDOW + 1):
            status, _, headers = self.fetch("/sso/oidc/start")
        self.assertEqual(status, 429)
        self.assertTrue(headers.get("Retry-After"), "o 429 precisa dizer quanto esperar")

    # -- descoberta ----------------------------------------------------------

    def test_document_declaring_another_issuer_is_refused(self):
        """Defesa contra mix-up: só há um emissor legítimo a comparar.

        O endereço responde 200 e entrega um documento bem formado — o que não
        bate é o `issuer` declarado dentro dele.
        """
        sso.forget_discoveries()
        # O mesmo endereço, pelo caminho combinado, funciona.
        self.assertEqual(sso.discover(self.issuer_url)["issuer"], self.issuer_url)
        sso.forget_discoveries()
        with self.assertRaises(sso.SSOFailure):
            sso.discover(self.issuer_url + "/outro")

    def test_issuer_without_tls_outside_loopback_is_refused(self):
        sso.forget_discoveries()
        with self.assertRaises(sso.SSOFailure):
            sso.discover("http://provedor-externo.invalid")


@unittest.skipUnless(
    sso.saml_available(),
    "python3-saml não está nesta imagem: a aba SAML aparece desabilitada, e é "
    "isso que os testes acima cobram. Com a biblioteca instalada (extra `saml` "
    "do pyproject), esta classe monta uma asserção ASSINADA de verdade e "
    "exercita o caminho inteiro.",
)
class SignedSamlAssertion(unittest.TestCase):
    """O fluxo SAML com uma asserção assinada por um provedor de mentira.

    Foi esta bancada que encontrou o defeito da porta vazia: sem porta na
    `base_url`, a biblioteca montava `https://painel.exemplo.com:/sso/saml/acs`
    -- com dois-pontos e sem número -- e recusava a própria asserção correta,
    dizendo que o destino não batia.
    """

    BASE_SP = "https://painel.exemplo.com"
    IDP = "https://idp.exemplo.com/metadata"

    @classmethod
    def setUpClass(cls):
        import shutil
        import subprocess

        if not shutil.which("openssl"):
            raise unittest.SkipTest("sem openssl para gerar o par de chaves")
        cls.tmp = tempfile.TemporaryDirectory()
        key = os.path.join(cls.tmp.name, "idp.key")
        certificate = os.path.join(cls.tmp.name, "idp.crt")
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
             "-keyout", key, "-out", certificate, "-days", "2",
             "-subj", "/CN=idp.exemplo.com"],
            check=True, capture_output=True,
        )
        cls.key = open(key).read()
        cls.certificate = open(certificate).read()
        cls.bare_certificate = "".join(
            line for line in cls.certificate.splitlines()
            if "BEGIN" not in line and "END" not in line
        )
        cls.config = sso.SSOConfig(
            provider="saml", base_url=cls.BASE_SP, idp_entity_id=cls.IDP,
            idp_sso_url="https://idp.exemplo.com/sso",
            idp_cert=cls.bare_certificate, domains=("empresa.com",),
        )

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        sso.forget_flow_state()

    def instant(self, offset=0):
        from datetime import datetime, timedelta, timezone

        return (datetime.now(timezone.utc) + timedelta(seconds=offset)).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

    def response(self, pending_request, *, audience=None, not_after=300, key=None,
                 certificate=None):
        from onelogin.saml2.utils import OneLogin_Saml2_Utils

        key = key or self.key
        certificate = certificate or self.certificate
        audience = audience or self.config.entity_id()
        acs = self.config.acs_url()
        identifier = "_a" + base64.b16encode(os.urandom(8)).decode()

        assertion = (
            f'<saml:Assertion xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"'
            f' ID="{identifier}" Version="2.0" IssueInstant="{self.instant()}">'
            f'<saml:Issuer>{self.IDP}</saml:Issuer>'
            f'<saml:Subject>'
            f'<saml:NameID Format="urn:oasis:names:tc:SAML:2.0:nameid-format:emailAddress">{EMAIL}</saml:NameID>'
            f'<saml:SubjectConfirmation Method="urn:oasis:names:tc:SAML:2.0:cm:bearer">'
            f'<saml:SubjectConfirmationData NotOnOrAfter="{self.instant(not_after)}"'
            f' Recipient="{acs}" InResponseTo="{pending_request}"/>'
            f'</saml:SubjectConfirmation></saml:Subject>'
            f'<saml:Conditions NotBefore="{self.instant(-60)}"'
            f' NotOnOrAfter="{self.instant(not_after)}">'
            f'<saml:AudienceRestriction><saml:Audience>{audience}</saml:Audience>'
            f'</saml:AudienceRestriction></saml:Conditions>'
            f'<saml:AuthnStatement AuthnInstant="{self.instant()}" SessionIndex="{identifier}">'
            f'<saml:AuthnContext><saml:AuthnContextClassRef>'
            f'urn:oasis:names:tc:SAML:2.0:ac:classes:Password'
            f'</saml:AuthnContextClassRef></saml:AuthnContext></saml:AuthnStatement>'
            f'</saml:Assertion>'
        )
        signed = OneLogin_Saml2_Utils.add_sign(assertion, key, certificate)
        if isinstance(signed, bytes):
            signed = signed.decode("utf-8")
        signed = signed.replace('<?xml version="1.0"?>', "").strip()

        envelope = (
            f'<samlp:Response xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol"'
            f' xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"'
            f' ID="_r{base64.b16encode(os.urandom(8)).decode()}" Version="2.0"'
            f' IssueInstant="{self.instant()}" Destination="{acs}"'
            f' InResponseTo="{pending_request}">'
            f'<saml:Issuer>{self.IDP}</saml:Issuer>'
            f'<samlp:Status><samlp:StatusCode'
            f' Value="urn:oasis:names:tc:SAML:2.0:status:Success"/></samlp:Status>'
            f'{signed}</samlp:Response>'
        )
        final = OneLogin_Saml2_Utils.add_sign(envelope, key, certificate)
        if isinstance(final, bytes):
            final = final.decode("utf-8")
        return base64.b64encode(final.encode("utf-8")).decode("ascii")

    def pending_request(self):
        identifier = sso.new_request_id()
        sso.register_pending(identifier)
        return identifier

    def test_happy_path_returns_the_email(self):
        pending_request = self.pending_request()
        payload = self.response(pending_request)
        self.assertEqual(sso.process_saml_response(self.config, payload, pending_request), EMAIL)

    def test_expired_assertion_is_refused(self):
        pending_request = self.pending_request()
        payload = self.response(pending_request, not_after=-120)
        with self.assertRaises(sso.SSOFailure):
            sso.process_saml_response(self.config, payload, pending_request)

    def test_audience_of_another_service_is_refused(self):
        """Uma asserção legítima emitida para OUTRO serviço não vale aqui."""
        pending_request = self.pending_request()
        payload = self.response(pending_request, audience="https://outro-servico.exemplo/metadata")
        with self.assertRaises(sso.SSOFailure):
            sso.process_saml_response(self.config, payload, pending_request)

    def test_signature_from_another_key_is_refused(self):
        import subprocess

        another = os.path.join(self.tmp.name, "outra.key")
        other_cert = os.path.join(self.tmp.name, "outra.crt")
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
             "-keyout", another, "-out", other_cert, "-days", "2",
             "-subj", "/CN=impostor.exemplo.com"],
            check=True, capture_output=True,
        )
        pending_request = self.pending_request()
        payload = self.response(
            pending_request, key=open(another).read(), certificate=open(other_cert).read()
        )
        with self.assertRaises(sso.SSOFailure):
            sso.process_saml_response(self.config, payload, pending_request)

    def test_same_assertion_cannot_be_used_twice(self):
        """Este controle é NOSSO: a biblioteca não guarda IDs já consumidos."""
        pending_request = self.pending_request()
        payload = self.response(pending_request)
        self.assertEqual(sso.process_saml_response(self.config, payload, pending_request), EMAIL)
        sso.register_pending(pending_request)
        with self.assertRaises(sso.SSOFailure):
            sso.process_saml_response(self.config, payload, pending_request)

    def test_sp_metadata_renders_without_errors(self):
        """A biblioteca devolve str ou bytes conforme o SP tenha certificado."""
        self.assertIn("EntityDescriptor", sso.sp_metadata(self.config))


class NewSsoFeatures(unittest.TestCase):
    """Testa conexão OIDC/SAML, modo simultâneo (both), salvaguarda anti-lockout e desativação de senha."""

    def test_fields_of_both_protocols_stay_outside_tabs(self):
        from litellm_rtksync.render import render_sso_modal

        modal = render_sso_modal({"saml_available": True}, "pt")
        before_tabs, _, tabs = modal.partition('<ul class="nav nav-tabs')
        for field_name in ("base_url", "allowed_domains", "allowed_emails"):
            selector = f'name="{field_name}"'
            self.assertIn(selector, before_tabs)
            self.assertNotIn(selector, tabs)

    def test_oidc_connection_test_without_issuer(self):
        ok, msg = sso.check_oidc_connection("")
        self.assertFalse(ok)
        self.assertIn("emissor", msg.lower())

    def test_oidc_connection_test_invalid_scheme(self):
        ok, msg = sso.check_oidc_connection("ftp://exemplo.com")
        self.assertFalse(ok)

    def test_saml_connection_test_missing_fields(self):
        ok, msg = sso.check_saml_connection("", "", "")
        self.assertFalse(ok)

    def test_saml_connection_test_short_certificate_refused(self):
        ok, msg = sso.check_saml_connection("https://idp.com", "http://127.0.0.1:5000/sso", "curto", "http://127.0.0.1:8080")
        self.assertFalse(ok)
        self.assertIn("truncado", msg.lower())

    def test_saml_connection_test_success(self):
        cert = base64.b64encode(b"A" * 64).decode()
        ok, msg = sso.check_saml_connection("https://idp.com", "http://127.0.0.1:5000/sso", cert, "http://127.0.0.1:8080")
        if not sso.saml_available():
            self.assertFalse(ok)
            self.assertIn("instalada", msg.lower())
        else:
            self.assertTrue(ok)
            self.assertIn("validados com sucesso", msg.lower())

    def test_anti_lockout_prevents_disabling_every_method(self):
        cfg = sso.SSOConfig(provider="", oidc_enabled=False, saml_enabled=False, password_enabled=False)
        self.assertTrue(cfg.password_is_on())

    def test_provider_both_enables_both_and_shows_buttons(self):
        cert = base64.b64encode(b"A" * 64).decode()
        cfg = sso.SSOConfig(
            provider="both", oidc_enabled=True, saml_enabled=True, password_enabled=True,
            base_url="http://127.0.0.1:8080", issuer="http://127.0.0.1:5000", client_id="c",
            idp_entity_id="idp", idp_sso_url="http://127.0.0.1:5000/sso", idp_cert=cert,
            domains=("empresa.com",), has_secret=True,
        )
        self.assertTrue(cfg.oidc_is_on())
        if sso.saml_available():
            self.assertTrue(cfg.saml_is_on())
        else:
            self.assertFalse(cfg.saml_is_on())
        self.assertTrue(cfg.password_is_on())


if __name__ == "__main__":
    unittest.main()
