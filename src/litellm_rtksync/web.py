"""Painel deste sincronizador, renderizado inteiramente no servidor.

Este módulo cuida do transporte — rotas, autenticação, cabeçalhos e ações. Todo
o HTML vive em `render.py` e tudo o que sabe de QUAL gateway se trata vive em
`gateway.py`: foi a mistura dessas três coisas num arquivo só que fez os painéis
irmãos divergirem sem que ninguém percebesse.

Mesma postura nos três, pelas mesmas razões:

- nada de JavaScript buscando dado: a página chega pronta, então não existe
  endpoint público servindo estado do gateway;
- cabeçalhos de segurança em **toda** resposta, inclusive no corpo do 401 — que
  é o que o navegador mostra quando se aperta ESC no diálogo do Basic Auth;
- nenhuma credencial aparece em corpo de resposta, log ou banner;
- POST de outra origem é recusado, porque o navegador anexa o Basic Auth
  sozinho num formulário de terceiro;
- rota que este servidor não serve responde 404 ANTES de qualquer exigência de
  sessão: "você precisa entrar" e "isso não existe" são respostas diferentes
  para perguntas diferentes.
"""

import base64
import io
import json
import os
import re
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import parse_qs, urlencode, urlparse

from .config import Settings
from .i18n import DEFAULT_LANGUAGE, LANGUAGES, normalize_language, translate
from .identity import PRODUCT_NAME
from .logs import get_logger
from .prefs import get_preference, set_preference
from .resources import SCRIPT_SOURCES
from . import boundary, legacy, protection, session, sso
from .render import render_dashboard, render_login_page, render_notice_page
from .cron import CronScheduler
from .gateway import card_counters, fallback_combos, status_counters
from .messages import in_language, localized
from .models import RegisteredModelRecord, VirtualKeyRecord, group_connections

# Tempo de vida do resultado da sondagem ao gateway. O /healthz é chamado a cada
# 15s pelo Docker; sem cache, cada chamada faria uma requisição HTTP de saída de
# até 3s, atrasando a resposta além do timeout do probe.
GATEWAY_PROBE_TTL_SECONDS = 30.0

# Erros de socket que significam apenas "o cliente desistiu antes de ler a
# resposta" — comportamento normal de health check, não falha do servidor.
CLIENT_DISCONNECT_ERRORS = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)

# Cache da sondagem ao gateway, compartilhado entre as threads do servidor.
_gateway_probe_cache: Dict[str, tuple] = {}
_gateway_probe_lock = threading.Lock()
# What the last real probe measured, for the gateway card: a cached answer takes no time.
_gateway_probe_measures: Dict[str, Dict[str, int]] = {}


def strip_markup(text: str) -> str:
    """Tira as etiquetas de um texto do catálogo destinado a virar aviso puro."""
    return re.sub(r"<[^>]+>", "", text)


class QuietThreadingHTTPServer(boundary.CappedServer):
    """Servidor multi-thread que não polui o log quando o cliente desconecta antes da hora."""

    daemon_threads = True
    request_queue_size = 64

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, CLIENT_DISCONNECT_ERRORS):
            return
        super().handle_error(request, client_address)


class DashboardHandler(BaseHTTPRequestHandler):
    """Rotas do painel, da autenticação à renderização, sem uma linha de HTML."""

    # O cabeçalho Server ia na PRIMEIRA linha de toda resposta -- inclusive no
    # 401, antes de qualquer autenticação -- anunciando "BaseHTTP/0.6
    # Python/3.14.7", ou seja, a versão exata do interpretador, logo acima da
    # CSP e do X-Frame-Options que o resto do cabeçalho instala. Versão exata é
    # o que um scanner precisa para escolher o exploit certo.
    #
    # version_string() também é sobrescrito porque o BaseHTTPRequestHandler
    # concatena server_version + " " + sys_version: com sys_version vazio, a
    # resposta sai com um espaço sobrando no fim do valor.
    server_version = PRODUCT_NAME
    sys_version = ""

    def version_string(self) -> str:
        return self.server_version

    settings: Optional[Settings] = None
    cron_scheduler: Optional[Any] = None
    # Quem entrou nesta requisição. Só o nome: a senha morre na conferência, e
    # guardar o par inteiro a deixaria ao alcance de qualquer trecho de
    # renderização.
    authenticated_user: str = ""
    # Segundos que uma leitura ou escrita no soquete pode ficar parada. Sem
    # isto (o padrão é esperar para sempre) uma conexão que não manda nada
    # segurava uma thread e um descritor até o outro lado desistir.
    timeout = 30
    # Maior corpo de POST aceito. O maior formulário do painel é o do acesso
    # federado, com um certificado dentro: cabe com muita folga.
    BODY_LIMIT = 1024 * 1024
    # Segundos até a porta Basic voltar a conferir senha para este endereço.
    basic_auth_delay: int = 0
    # A sessão do cookie desta requisição; None quando quem entrou usou Basic.
    current_session: Optional[session.Session] = None
    # Prazo do pedido inteiro; o `timeout` acima é só por leitura.
    REQUEST_DEADLINE = boundary.REQUEST_DEADLINE
    engine: Optional[Any] = None
    last_cycle: Dict[str, Any] = {}
    _lock = threading.Lock()

    def setup(self):
        super().setup()
        self.rfile.close()
        self.rfile = io.BufferedReader(
            boundary.DeadlineReader(self.connection, self.REQUEST_DEADLINE, self.timeout)
        )

    def log_message(self, format, *args):
        # O log de acesso do http.server escreve em stderr sem passar pelo
        # logger, e carrega a linha de requisição inteira. Silenciado.
        return

    # -- autenticação -------------------------------------------------------

    def check_auth(self) -> bool:
        """Duas portas, e elas NÃO servem ao mesmo visitante.

        O cookie é a porta do navegador, e é a única que tem tranca do lado de
        dentro: "Sair" encerra a sessão no servidor e apaga o cookie. O Basic Auth não tem logout --
        o navegador guarda a credencial e a reenvia sozinho até a janela
        fechar, e não existe cabeçalho que mande ele esquecer. Enquanto a
        navegação aceitava Basic, o botão Sair apagava o cookie e a próxima
        visita entrava de novo pela outra porta: o botão mentia.

        Por isso quem pede HTML (um navegador) precisa de SESSÃO, e só. Quem
        não pede HTML -- curl, script, monitoramento -- continua com Basic
        Auth, que é o esquema que essas ferramentas sabem usar sem guardar
        estado, e para as quais "sair" não quer dizer nada.
        """
        self.basic_auth_delay = 0
        self.current_session = None
        if not self.settings:
            return True

        opened = session.read_session(
            session.session_from_header(self.headers.get("Cookie", ""))
        )
        if (
            opened
            and opened.user.startswith(sso.FEDERATED_SESSION_PREFIX)
            and not sso.federated_session_still_valid(opened.user, self.sso_config())
        ):
            # Saiu da allowlist, ou o acesso federado foi desligado: o cookie
            # ainda está na validade, mas a pessoa já não entraria.
            opened = None
        if opened:
            self.current_session = opened
            self.authenticated_user = opened.user
            return True

        if "text/html" in self.headers.get("Accept", ""):
            return False

        header = self.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return False
        # O teto de tentativas vale também aqui, numa janela só desta porta. Com
        # ela esgotada a senha nem é conferida: responder diferente para a senha
        # certa seria entregar o veredito que o teto existe para negar.
        address = self.client_ip()
        key = protection.basic_key(address)
        exhausted, retry_after = protection.window_exhausted(key)
        if exhausted:
            self.basic_auth_delay = retry_after
            return False
        try:
            decoded = base64.b64decode(header[6:].strip()).decode("utf-8")
        except Exception:
            return False
        if ":" not in decoded:
            return False
        user, password = decoded.split(":", 1)
        # Uma conferência por vez, da pergunta à anotação da falha: em paralelo,
        # todos os pedidos passavam pela pergunta acima antes de a primeira
        # falha ser anotada, e o teto não segurava quem abrisse muitas conexões.
        with protection.PASSWORD_CHECK_LOCK:
            exhausted, retry_after = protection.window_exhausted(key)
            if exhausted:
                self.basic_auth_delay = retry_after
                return False
            if self.check_basic(user, password):
                self.authenticated_user = user
                return True
            # Só a falha é anotada: todo pedido por Basic traz a credencial, e
            # contar os que acertam faria o monitoramento gastar a janela.
            protection.register_attempt(key)
            now_full = protection.window_exhausted(key)[0]
        get_logger().warning("[LOGIN] credencial recusada na porta Basic, de %s", address)
        if now_full:
            get_logger().warning("[LOGIN] teto de tentativas atingido na porta Basic, de %s", address)
        return False

    def check_basic(self, user: str, password: str) -> bool:
        """A senha desta porta. Com o login local desligado, só a de recuperação.

        É a saída de emergência, e não um segundo formulário por onde a senha que
        foi desligada continuasse entrando.
        """
        if sso.load(self.prefs_path(), self.sso_base_dir()).password_is_on():
            # Credenciais salvas, padrão de fábrica e a de recuperação são
            # avaliadas no Settings, num lugar só.
            return self.settings.verify_credentials(user, password)
        return self.settings.is_recovery_credential(user, password)

    def client_ip(self) -> str:
        """O endereço que o freio conta: o da conexão, ou o que um proxy listado declarou."""
        return boundary.client_ip(
            protection.client_ip(self.client_address),
            self.headers.get_all("X-Forwarded-For"),
            getattr(self.settings, "trusted_proxies", ()),
        )

    def require_auth(self) -> bool:
        """Deixa passar quem tem sessão ou Basic válido; responde o resto sozinha."""
        if self.check_auth():
            return True

        if self.basic_auth_delay:
            self.send_429(self.basic_auth_delay)
            return False

        lang = self.resolve_language()

        # Quem pediu HTML é um navegador: mandamos para o formulário, que é
        # página nossa -- traduzida, com a cara do painel e com logout. O 401
        # com WWW-Authenticate fica para quem NÃO pediu HTML (curl, scripts,
        # monitoramento), que é quem sabe responder a ele.
        if "text/html" in self.headers.get("Accept", "") and urlparse(self.path).path != "/login":
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", "/login")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return False

        body = render_notice_page(
            translate("auth.required", lang), translate("auth.required_body", lang)
        )
        self.send_response(HTTPStatus.UNAUTHORIZED)
        self.send_header("WWW-Authenticate", f'Basic realm="{PRODUCT_NAME}"')
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.write_body(body)
        return False

    def is_same_origin_request(self) -> bool:
        """Recusa POST disparado por outro site.

        O navegador anexa o cookie e o Basic Auth sozinho, e um formulário
        urlencoded não dispara preflight: sem esta checagem, uma página maliciosa
        trocaria a senha do painel. Com sessão de cookie, pedido sem prova de
        origem é recusado; script com Basic não manda nenhuma.
        """
        with_session = self.current_session is not None
        return boundary.same_origin(self.headers, browser=with_session, with_session=with_session)

    # -- cabeçalhos ---------------------------------------------------------

    # Política de segurança aplicada a TODAS as respostas, não só à página
    # principal: o 401, o aviso de credenciais trocadas e os redirects também
    # são HTML que o navegador renderiza.
    SECURITY_HEADERS = (
        ("Referrer-Policy", "same-origin"),
        ("X-Content-Type-Options", "nosniff"),
        ("X-Frame-Options", "DENY"),
        (
            "Content-Security-Policy",
            # Restrita ao que a página realmente carrega: o Bootstrap e os
            # ícones vêm do jsDelivr, as fontes do Google. connect-src 'self'
            # porque o painel é inteiramente renderizado no servidor, então um
            # HTML injetado não tem para onde exfiltrar.
            "default-src 'self'; "
            f"script-src {SCRIPT_SOURCES}; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net "
            "https://fonts.googleapis.com; "
            "font-src 'self' https://cdn.jsdelivr.net https://fonts.gstatic.com data:; "
            # As bandeiras do seletor de idioma são SVG que o CSS do
            # flag-icons busca no mesmo CDN. Sem esta origem elas simplesmente
            # não aparecem, e não há erro visível na tela para denunciar a falta.
            "img-src 'self' data: https://cdn.jsdelivr.net; "
            "connect-src 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'none'"
        ),
    )

    def end_headers(self):
        """Injeta os cabeçalhos de segurança antes de fechar o bloco.

        Aqui e não na rota: o 401 e a página de aviso também são HTML que o
        navegador renderiza, e emiti-los só na página principal deixava
        justamente essas duas sem proteção alguma.
        """
        sent_headers = {name for name, _ in self._headers_buffer_names()}
        for name, value in self.SECURITY_HEADERS:
            if name.lower() not in sent_headers:
                self.send_header(name, value)
        super().end_headers()

    def _headers_buffer_names(self):
        """Nomes já enfileirados nesta resposta, para não duplicar cabeçalho."""
        for line in getattr(self, "_headers_buffer", []) or []:
            try:
                text = line.decode("latin-1", "ignore")
            except Exception:
                continue
            if ":" in text:
                yield text.split(":", 1)[0].strip().lower(), text

    # -- rotas --------------------------------------------------------------

    # Rotas que este servidor conhece. Serve para uma só decisão, tomada ANTES
    # de exigir sessão: o que não está aqui é 404, e não um convite a fazer
    # login para depois descobrir que a página nunca existiu.
    #
    # Rota REAL e protegida continua mandando para /login -- é a diferença entre
    # "você precisa entrar" e "isso não existe".
    KNOWN_ROUTES = {
        "/", "/index.html", "/healthz", "/login", "/logout", "/robots.txt",
        "/favicon.ico", "/credentials-updated",
    }
    KNOWN_PREFIXES = ("/api/", "/actions/")

    def route_exists(self, path: str) -> bool:
        if path in self.KNOWN_ROUTES or path.startswith(self.KNOWN_PREFIXES):
            return True
        # SEM CONFIGURAÇÃO, NADA MUDA: as rotas do acesso federado só existem
        # quando há provedor configurado E ligado. Desligado, elas devolvem 404
        # pelo mesmo caminho de qualquer outra rota que nunca existiu -- um
        # painel que nunca ligou SSO não tem nem superfície nova para sondar.
        return path.startswith("/sso/") and self.sso_is_on()

    def refuse_unknown_route(self, path: str) -> bool:
        """Devolve True e responde 404 quando a rota não existe neste servidor."""
        if self.route_exists(path):
            return False
        self.send_error(HTTPStatus.NOT_FOUND, "Not found")
        return True

    def public_address(self) -> str:
        """A URL pública que o acesso federado declara, se houver."""
        if not self.settings:
            return ""
        return sso.load(self.prefs_path(), self.sso_base_dir()).base_url

    def refuse_unknown_host(self) -> bool:
        """421 para um `Host` que o painel não reconhece. Ver `fronteira.host_aceito`."""
        header = self.headers.get("Host", "")
        if boundary.host_accepted(
            header, getattr(self.settings, "allowed_hosts", ()), self.public_address
        ):
            return False
        if boundary.should_warn(header):
            get_logger().warning(
                "[DASHBOARD] pedido recusado: o Host %s não está em ALLOWED_HOSTS", header
            )
        lang = self.resolve_language()
        self.respond_html(
            render_notice_page(
                translate("security.host_title", lang), translate("security.host_body", lang)
            ),
            HTTPStatus.MISDIRECTED_REQUEST,
        )
        return True

    def do_GET(self):
        # Uma leitura de configuração por requisição: a conexão pode ser
        # reaproveitada, e uma configuração salva no pedido anterior tem de
        # valer no seguinte.
        self._sso_config_cache = None
        self.path = legacy.current_path(self.path)
        path = urlparse(self.path).path
        if self.refuse_unknown_route(path):
            return
        if path == "/healthz":
            self.serve_healthz()
            return
        if self.refuse_unknown_host():
            return

        # Público de propósito, e servido antes da sessão: um rastreador não tem
        # credencial, e a única forma de ele ler a regra é ela não exigir uma. O
        # painel não deve aparecer em índice de busca nenhum.
        if path == "/robots.txt":
            body = b"User-agent: *\nDisallow: /\n"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.write_body(body)
            return

        # A página de login é pública por definição: exigir sessão para exibir o
        # formulário que cria a sessão seria um círculo fechado.
        if path == "/login":
            query = parse_qs(urlparse(self.path).query)
            message = ""
            if "logout" in query:
                message = translate("auth.logged_out", self.resolve_language())
            self.serve_login_page(message=message)
            return

        # Servida ANTES do require_auth de propósito: o navegador ainda está com
        # a senha antiga neste instante, e exigir autenticação aqui daria um 401
        # cru exatamente depois de a troca ter dado certo.
        if path == "/credentials-updated":
            self.serve_credentials_updated()
            return

        # A ida ao provedor de identidade e a volta dele acontecem SEM sessão --
        # é a sessão que elas existem para criar, e quem chama a volta é o
        # provedor, que não tem cookie nosso para apresentar. Todas passam pelo
        # MESMO teto por endereço do formulário de login, e todas só existem
        # quando o acesso federado está ligado (ver `rota_existe`).
        if path == "/sso/oidc/start":
            self.start_oidc()
            return
        if path == "/sso/oidc/callback" or path.rstrip("/") == "/sso/callback":
            self.receive_oidc()
            return

        if path == "/sso/saml/start":
            self.start_saml()
            return

        if path == "/favicon.ico":
            self.serve_favicon()
            return

        if not self.require_auth():
            return

        if path in ("/", "/index.html"):
            self.serve_dashboard(parse_qs(urlparse(self.path).query))
        elif path == "/api/status":
            self.serve_api_status()
        elif path == "/sso/saml/metadata":
            # Protegida de propósito: ver serve_saml_metadata.
            self.serve_saml_metadata()
        elif path == "/api/cron-status":
            self.serve_cron_status()
        elif path == "/logout":
            self.handle_logout()
        else:
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def do_POST(self):
        self._sso_config_cache = None
        self.path = legacy.current_path(self.path)
        if self.refuse_unknown_host():
            return
        request_path = urlparse(self.path).path
        if request_path == "/login":
            self.handle_login()
            return
        if request_path == "/logout":
            self.handle_logout()
            return

        # O ACS é disparado pelo PROVEDOR, de outra origem e ainda sem sessão:
        # é este POST que cria a sessão. A guarda de mesma origem o recusaria
        # sempre, e ele não depende dela -- a autenticidade vem da assinatura
        # XML e do InResponseTo, não do cabeçalho Origin.
        if request_path == "/sso/saml/acs":
            # Public only while single sign-on is on, like the other /sso/ routes.
            if self.refuse_unknown_route(request_path):
                return
            self.receive_saml()
            return

        if not self.require_auth():
            return

        if not self.is_same_origin_request():
            # Redireciona com aviso em vez de devolver um 403 cru: o operador
            # precisa entender o que houve, e um 403 na tela depois de tentar
            # trocar a senha parece um defeito do painel.
            self.redirect_to_dashboard(
                "danger", translate("security.cross_origin", self.resolve_language())
            )
            return

        body = self.read_body()
        if body is None:
            return
        fields = parse_qs(body.decode("utf-8", errors="replace"))

        route = urlparse(self.path).path
        fields = legacy.current_fields(route, fields)
        # Ações do painel: executam e redirecionam de volta para a página
        # renderizada (POST-Redirect-GET), sem JSON no navegador. O aviso viaja
        # na querystring e o jQuery do `render.py` o apaga da barra de endereços
        # assim que a página desenha -- senão o F5 traria de volta a mensagem de
        # algo que já aconteceu.
        if route.startswith("/actions/"):
            self.handle_dashboard_action(route, fields)
            return
        if route == "/api/sso/test-oidc":
            self.handle_sso_test_oidc(body)
            return
        if route == "/api/sso/test-saml":
            self.handle_sso_test_saml(body)
            return
        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    # -- respostas ----------------------------------------------------------

    def write_body(self, body: bytes) -> None:
        """Escreve o corpo tolerando o cliente ter fechado a conexão antes da leitura."""
        try:
            self.wfile.write(body)
        except CLIENT_DISCONNECT_ERRORS:
            # O navegador fechou antes de ler. Não é erro do servidor, e deixar
            # subir enchia o log de traceback a cada recarga cancelada.
            self.close_connection = True

    def respond_html(self, body: bytes, status: HTTPStatus = HTTPStatus.OK) -> None:
        """Resposta HTML completa: Content-Length montado antes de qualquer escrita."""
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        query = parse_qs(urlparse(self.path).query)
        if "lang" in query and query["lang"]:
            lang = normalize_language(query["lang"][0])
            if lang in LANGUAGES:
                secure = self.is_secure_connection()
                s = "; Secure" if secure else ""
                self.send_header(
                    "Set-Cookie",
                    f"rtksync_lang={lang}; Path=/; Max-Age=31536000; SameSite=Lax{s}",
                )
                if self.settings and getattr(self, "authenticated_user", None):
                    try:
                        set_preference(self.prefs_path(), "language", lang)
                    except Exception:
                        pass
        self.end_headers()
        self.write_body(body)

    def respond_json(self, body: bytes) -> None:
        """Resposta JSON. Nunca é cacheável: o que ela carrega é estado vivo."""
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.write_body(body)

    def redirect_to_dashboard(self, tone: str, message: str) -> None:
        """Volta para a página com uma mensagem de resultado (POST-Redirect-GET)."""
        query = urlencode({"notice": message, "tone": tone})
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", f"/?{query}")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def read_body(self) -> Optional[bytes]:
        """Corpo do POST. `None` quando o tamanho declarado não serve; aí já respondeu.

        Três das leituras de corpo acontecem antes de qualquer credencial. Sem
        teto, cada megabyte enviado custava o triplo em memória do processo que
        também sincroniza; e um tamanho negativo mandava ler até o outro lado
        fechar a conexão.
        """
        # Só dígitos ASCII: `int` aceita também "+7" e "1_0", que não são um
        # tamanho e que outro leitor do mesmo pedido (um proxy na frente)
        # entende de outro jeito, ou recusa. O `isascii` vem junto porque "²"
        # passa em `isdigit` e levanta em `int`.
        declared_length = str(self.headers.get("Content-Length") or "0").strip()
        size = int(declared_length) if declared_length.isascii() and declared_length.isdigit() else -1
        if size < 0:
            self.close_connection = True
            self.send_error(HTTPStatus.BAD_REQUEST, "Bad Content-Length")
            return None
        if size > self.BODY_LIMIT:
            # Recusado sem ler: o corpo fica no soquete, e a conexão é fechada.
            self.close_connection = True
            self.send_error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Body too large")
            return None
        return self.rfile.read(size) if size else b""

    def send_429(self, retry_after_seconds: int) -> None:
        """Pedidos demais: 429 com Retry-After, que é o que um cliente correto lê."""
        lang = self.resolve_language()
        body = render_notice_page(
            translate("auth.too_many", lang),
            translate("auth.too_many_body", lang, seconds=retry_after_seconds),
        )
        self.send_response(HTTPStatus.TOO_MANY_REQUESTS)
        self.send_header("Retry-After", str(retry_after_seconds))
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.write_body(body)

    def serve_credentials_updated(self) -> None:
        """Confirma a troca de senha sem exigir a credencial que acabou de mudar."""
        lang = self.resolve_language()
        self.respond_html(
            render_notice_page(
                translate("auth.updated_title", lang),
                translate("auth.updated_body", lang),
                translate("auth.updated_link", lang),
            )
        )

    def serve_cron_status(self) -> None:
        """Estado do agendador. O histórico só traz contagens e ações, nunca credencial."""
        cron = self.cron_scheduler.get_status() if self.cron_scheduler else {"active": False}
        self.respond_json(json.dumps(cron, ensure_ascii=False, indent=2).encode("utf-8"))

    def serve_healthz(self) -> None:
        """Health check do Docker: barato, sem cache do navegador e sem exceção no log.

        A sondagem ao gateway passa por probe_gateway, que memoriza o resultado;
        sem isso cada probe pagava até 3s de HTTP de saída e estourava o timeout
        do healthcheck, que fechava o socket e gerava BrokenPipeError.
        """
        gateway_ok = self.probe_gateway()

        if gateway_ok:
            status, body = HTTPStatus.OK, b"OK"
        else:
            status, body = HTTPStatus.SERVICE_UNAVAILABLE, b"LITELLM_UNREACHABLE"

        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.write_body(body)

    # -- entrada ------------------------------------------------------------


    def serve_favicon(self) -> None:
        """204: o ícone da aba vem do data URI embutido, não de um arquivo.

        Servir o SVG por aqui o deixaria atrás da autenticação, e a aba ficaria
        sem ícone até o operador entrar -- foi por isso que ele virou data URI.
        Mas devolver 404 faria o navegador registrar um erro em toda visita, já
        que ele pede `/favicon.ico` por conta própria. 204 encerra a conversa
        sem corpo e sem erro.
        """
        self.send_response(HTTPStatus.NO_CONTENT)
        for name, value in self.SECURITY_HEADERS:
            self.send_header(name, value)
        self.send_header("Cache-Control", "public, max-age=86400")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def login_page(
        self, lang: str, error: str = "", with_challenge: bool = True, message: str = ""
    ) -> bytes:
        """Monta o formulário de entrada com o desafio que o endereço merece.

        The page always shows the challenge. The server requires an answer after a few
        failures, and checks it whenever one is sent.

        `com_desafio=False` é a recusa do acesso federado, e o motivo é o
        oposto: lá a página tem de sair IDÊNTICA para toda falha, e um desafio
        sorteado a cada recusa mudaria o corpo -- que é exatamente o sinal que
        conta ao atacante em que ponto do fluxo ele parou.
        """
        challenge = protection.new_challenge() if with_challenge else ""
        cfg = sso.load(self.prefs_path(), self.sso_base_dir())
        oidc_label_name = ""
        if cfg.oidc_is_on() and sso.try_discover(cfg.issuer):
            oidc_label_name = cfg.oidc_name()
        saml_label_name = ""
        if cfg.saml_is_on():
            saml_label_name = cfg.saml_name()
        return render_login_page(
            lang,
            error,
            challenge,
            protection.DIFFICULTY,
            oidc_label_name=oidc_label_name,
            saml_label_name=saml_label_name,
            password_enabled=cfg.password_is_on(),
            message=message,
        )

    def serve_login_page(self, error: str = "", message: str = "") -> None:
        """Formulário de entrada: a porta do navegador para o painel."""
        self.respond_html(self.login_page(self.resolve_language(), error, message=message))

    def is_secure_connection(self) -> bool:
        """Determina se a requisição veio por canal seguro (HTTPS).

        Detecta via proxy reverso (cabeçalhos X-Forwarded-Proto, X-Forwarded-Scheme,
        X-Forwarded-Ssl, Front-End-Https) ou quando o SSO foi configurado com uma
        base_url https:// e o pedido veio endereçado ao host dela.
        """
        proto = (self.headers.get("X-Forwarded-Proto") or "").lower().strip()
        if proto == "https":
            return True
        scheme = (self.headers.get("X-Forwarded-Scheme") or "").lower().strip()
        if scheme == "https":
            return True
        if (self.headers.get("X-Forwarded-Ssl") or "").lower().strip() == "on":
            return True
        if (self.headers.get("Front-End-Https") or "").lower().strip() == "on":
            return True
        try:
            cfg = self.sso_config()
            base = cfg.get("base_url") if isinstance(cfg, dict) else getattr(cfg, "base_url", "")
            base = str(base or "").strip()
            if self.sso_is_on() and base.lower().startswith("https://"):
                # Só para o pedido endereçado ao nome público. Quem entra pela
                # porta publicada em HTTP puro (o caminho de volta quando o
                # provedor de identidade está fora) receberia um cookie que o
                # navegador não devolve, e ficaria sem sessão.
                # Nome E porta: essa porta costuma ser alcançada pelo mesmo
                # nome do endereço público, só com outro número depois dele.
                public_url = urlparse(base)
                request = urlparse("//" + str(self.headers.get("Host") or ""))
                same_name = bool(public_url.hostname) and request.hostname == public_url.hostname
                return same_name and (request.port or 443) == (public_url.port or 443)
        except Exception:
            pass
        return False

    def handle_login(self) -> None:
        """Valida a credencial do formulário e emite o cookie de sessão."""
        # Antes de contar: uma página de outro site, no navegador do operador,
        # gastava a janela dele e o deixava de fora.
        if not boundary.same_origin(self.headers, browser=True):
            lang = self.resolve_language()
            self.respond_html(
                self.login_page(lang, translate("security.cross_origin", lang)),
                HTTPStatus.FORBIDDEN,
            )
            return
        address = self.client_ip()

        # Teto por janela: o que para o script que tenta mil senhas por minuto.
        if not self.charge_attempt(address):
            return

        body = self.read_body()
        if body is None:
            return
        fields = legacy.current_fields("/login", parse_qs(body.decode("utf-8", "replace")))
        user = (fields.get("username") or [""])[0]
        password = (fields.get("password") or [""])[0]

        cfg = sso.load(self.prefs_path(), self.sso_base_dir())
        if not cfg.password_is_on():
            self.serve_login_page(translate("auth.password_disabled", self.resolve_language()))
            return

        # Desafio captcha para evitar bots automatizados.
        challenge = (fields.get("challenge") or [""])[0]
        answer = (fields.get("answer") or [""])[0]
        if challenge or protection.needs_challenge(address):
            if not protection.answer_matches(
                challenge, answer, protection.difficulty_for(address)
            ):
                protection.record_failure(address)
                get_logger().warning("[LOGIN] desafio recusado no formulário, de %s", address)
                self.serve_login_page(translate("auth.challenge_failed", self.resolve_language()))
                return

        # A espera cresce a cada falha seguida. É do lado do servidor: não há
        # nada no cliente para desligar.
        delay = protection.failure_delay(address)
        if delay:
            time.sleep(delay)

        # Um login iniciado com a senha anterior não pode emitir um
        # cookie assinado com o segredo posterior à troca.
        with session.CREDENTIALS_LOCK:
            credential_is_valid = self.settings and self.settings.verify_credentials(user, password)
            cookie = session.issue_session(
                user, recovery=self.settings.is_recovery_credential(user, password)
            ) if credential_is_valid else None
        if cookie is None:
            # Mensagem única para usuário errado e senha errada: distinguir os
            # dois conta a quem tenta qual metade já acertou.
            protection.record_failure(address)
            get_logger().warning("[LOGIN] credencial recusada no formulário, de %s", address)
            self.serve_login_page(translate("auth.login_failed", self.resolve_language()))
            return

        protection.clear_after_success(address)
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", "/")
        secure = self.is_secure_connection()
        self.send_header(
            "Set-Cookie", session.set_cookie_header(cookie, secure=secure)
        )
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def charge_attempt(self, address: str) -> bool:
        """Conta uma tentativa no teto do formulário. False quando já respondeu 429."""
        allowed, retry_after = protection.register_attempt(address)
        if allowed:
            return True
        if protection.just_went_over_the_cap(address):
            get_logger().warning("[LOGIN] teto de tentativas atingido, de %s", address)
        self.send_429(retry_after)
        return False

    def handle_logout(self) -> None:
        """Encerra a sessão no servidor e apaga o cookie. O Basic Auth não tem equivalente."""
        if not boundary.sign_out_allowed(self.command, self.headers):
            self.send_error(HTTPStatus.FORBIDDEN, "Sign-out refused: use the panel's button")
            return
        session.end_session(session.session_from_header(self.headers.get("Cookie", "")))
        self.authenticated_user = ""
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", "/login?logout=1")
        secure = self.is_secure_connection()
        self.send_header("Set-Cookie", session.clear_cookie_header(secure=secure))
        self.send_header("Set-Cookie", session.clear_state_cookie_header(secure=secure))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Content-Length", "0")
        self.end_headers()

    # -- acesso federado ----------------------------------------------------
    #
    # As rotas públicas a mais, e todas passam pelo MESMO teto por endereço do
    # formulário de login: a ida ao provedor e a volta dele acontecem sem
    # sessão -- é a sessão que elas existem para criar.

    def sso_throttle(self) -> bool:
        """Aplica o teto por endereço. Devolve True quando já respondeu 429."""
        return not self.charge_attempt(protection.sso_key(self.client_ip()))

    def refused_as_embed(self) -> bool:
        """Answers 403 when another site's page embeds a sign-in route; nothing is counted."""
        if not boundary.cross_site_embed(self.headers):
            return False
        self.send_error(HTTPStatus.FORBIDDEN, "Cross-site request refused")
        return True

    def record_sso_failure(self, reason: Any) -> None:
        """O motivo vai para o log interno; a tela recebe a mensagem genérica.

        Nada do que passa por aqui carrega credencial: nem o `code`, nem os
        tokens, nem o segredo do cliente. O que se registra é o passo que falhou.
        """
        get_logger().warning("[SSO] fluxo recusado: %s", reason)

    def refuse_sso(self) -> None:
        """Mensagem ÚNICA para toda falha do fluxo federado.

        Distinguir "state trocado" de "e-mail fora da lista" conta ao atacante
        em que ponto do fluxo ele parou. O formulário local vem junto: quem tem
        senha entra mesmo com o provedor recusando.

        O cookie de estado é de uso único: recusada a volta, ele sai junto, para
        que uma segunda tentativa com o mesmo `state` não encontre nada com que
        comparar.
        """
        lang = self.resolve_language()
        body = self.login_page(lang, translate("sso.failed", lang), with_challenge=False)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        secure = self.is_secure_connection()
        self.send_header("Set-Cookie", session.clear_state_cookie_header(secure=secure))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.write_body(body)

    def land_federated_session(self, email: str) -> None:
        """Emite o MESMO cookie assinado do formulário e aterrissa em "/".

        NÃO é um 302: no Chrome, uma cadeia de redirecionamento iniciada em
        outro site não carrega o cookie `SameSite=Strict` no salto seguinte, e o
        operador cairia em `/login` com uma sessão válida no bolso.

        O destino é SEMPRE "/". Nenhum parâmetro de retorno vira destino, aqui
        ou em qualquer lugar: isso seria redirecionamento aberto autenticado.
        """
        lang = self.resolve_language()
        body = self.landing_page(lang)
        # O prefixo "sso:" distingue no rodapé e no log quem entrou pela porta
        # federada, sem inventar uma segunda forma de sessão: o cookie é o mesmo.
        get_logger().info("[SSO] sessão emitida para uma identidade federada")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        secure = self.is_secure_connection()
        self.send_header(
            "Set-Cookie",
            session.set_cookie_header(
                session.issue_session(sso.FEDERATED_SESSION_PREFIX + email), secure=secure
            ),
        )
        # O cookie de ida já cumpriu o papel: uso único.
        self.send_header("Set-Cookie", session.clear_state_cookie_header(secure=secure))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.write_body(body)

    def check_local_password(self, password: str) -> bool:
        """Confere a senha do PAINEL, nunca a identidade federada da sessão.

        Quem entrou pelo provedor de identidade não tem senha local -- e é
        exatamente por isso que ela é exigida ao salvar a configuração: é o que
        um cookie sequestrado não entrega. A credencial de recuperação entra
        sempre, com provedor vivo ou morto: é ela que salva quem precisa
        DESLIGAR o acesso federado e não lembra a senha do painel.
        """
        if not self.settings or not password:
            return False
        user = self.authenticated_user
        if not user or user.startswith(sso.FEDERATED_SESSION_PREFIX):
            # A sessão federada não tem conta local: vale a do painel, e não o
            # e-mail de quem entrou.
            user = self.settings.get_local_user()
        if self.settings.verify_credentials(user, password):
            return True
        return self.settings.verify_credentials("admin", password)

    def sso_config(self) -> "sso.SSOConfig":
        """Configuração do acesso federado, lida uma vez por requisição.

        A leitura é barata mas não é de graça -- são onze chaves no SQLite -- e
        o mesmo pedido a consulta na autenticação, na tela e no despacho.
        """
        stored = getattr(self, "_sso_config_cache", None)
        if stored is None:
            if self.settings:
                stored = sso.load(self.prefs_path(), self.settings.get_sso_secret_path())
            else:
                stored = sso.SSOConfig(
                    disabled_in_env=sso.disabled_by_environment()
                )
            self._sso_config_cache = stored
        return stored

    def sso_is_on(self) -> bool:
        """Há provedor configurado E completo? É o que decide se as rotas existem."""
        return self.sso_config().is_on()

    def sso_base_dir(self) -> str:
        """Diretório do segredo do cliente: o mesmo das credenciais locais.

        Nunca $HOME por atalho -- o segredo tem de cair no volume de dados, ou
        ele some quando o container é recriado e o SSO se desliga sozinho.
        """
        if not self.settings:
            return ""
        if hasattr(self.settings, "get_sso_secret_path"):
            return self.settings.get_sso_secret_path()
        return os.path.dirname(self.settings.get_auth_file_path())

    def landing_page(self, lang: str) -> bytes:
        """A tela intermediária que carrega o cookie recém-emitido."""
        return render_notice_page(
            translate("sso.entering", lang),
            translate("sso.entering_body", lang),
            meta_refresh="0;url=/",
        )

    def start_oidc(self) -> None:
        """Ida ao provedor, com PKCE S256 e o estado num cookie assinado."""
        if self.refused_as_embed() or self.sso_throttle():
            return
        config = self.sso_config()
        if not config:
            self.refuse_sso()
            return
        cfg_obj = sso._config_from(config) if isinstance(config, dict) else config
        if not cfg_obj.oidc_is_on():
            self.refuse_sso()
            return
        try:
            document = sso.discover(cfg_obj.issuer)
        except sso.SSOFailure as error:
            # Descoberta quebrada não trava o login local: a tela volta com o
            # formulário de sempre.
            self.record_sso_failure(error)
            self.refuse_sso()
            return

        state = sso.new_flow_secret()
        nonce = sso.new_flow_secret()
        verifier = sso.new_verifier()
        self.send_response(HTTPStatus.FOUND)
        self.send_header(
            "Location", sso.authorization_url(document, cfg_obj, state, nonce, verifier)
        )
        secure = self.is_secure_connection()
        self.send_header(
            "Set-Cookie",
            session.set_state_cookie_header(
                session.issue_sso_state(state, nonce, verifier),
                secure=secure,
            ),
        )
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def receive_oidc(self) -> None:
        """Volta do provedor. Valida TUDO antes de emitir sessão."""
        if self.refused_as_embed() or self.sso_throttle():
            return
        config = self.sso_config()
        if not config:
            self.refuse_sso()
            return
        cfg_obj = sso._config_from(config) if isinstance(config, dict) else config
        if not cfg_obj.oidc_is_on():
            self.refuse_sso()
            return

        query = parse_qs(urlparse(self.path).query)
        try:
            stored = session.read_sso_state(
                session.state_from_header(self.headers.get("Cookie", ""))
            )
            if not stored:
                raise sso.SSOFailure("volta sem cookie de estado íntegro")
            # Uso único, e consumido ANTES de qualquer outra conferência.
            if sso.state_already_used(stored["state"]):
                raise sso.SSOFailure("estado já gasto: volta repetida")
            if not sso.same_text((query.get("state") or [""])[0], stored["state"]):
                raise sso.SSOFailure("state da query difere do state do cookie")
            if query.get("error"):
                raise sso.SSOFailure("o provedor devolveu erro na volta")
            code = (query.get("code") or [""])[0]
            if not code:
                raise sso.SSOFailure("volta sem code")

            document = sso.discover(cfg_obj.issuer)
            secret, _ = sso.read_secret(self.settings.get_sso_secret_path())
            tokens = sso.exchange_code(document, cfg_obj, secret, code, stored["verifier"])
            payload = sso.decode_payload(tokens["id_token"])
            sso.verify_id_token(payload, cfg_obj, stored["nonce"])
            userinfo = sso.fetch_userinfo(document, tokens["access_token"])
            email = sso.email_from_userinfo(userinfo, payload)
            if not sso.email_allowed(email, cfg_obj):
                raise sso.SSOFailure("e-mail fora da lista de autorizados")
        except sso.SSOFailure as error:
            self.record_sso_failure(error)
            self.refuse_sso()
            return

        protection.clear_after_success(protection.sso_key(self.client_ip()))
        self.land_federated_session(email)

    def start_saml(self) -> None:
        """AuthnRequest por HTTP-Redirect binding, com o ID guardado no servidor."""
        if self.refused_as_embed() or self.sso_throttle():
            return
        config = self.sso_config()
        if not config:
            self.refuse_sso()
            return
        cfg_obj = sso._config_from(config) if isinstance(config, dict) else config
        if not cfg_obj.saml_is_on():
            self.refuse_sso()
            return
        identifier = sso.new_request_id()
        # No SERVIDOR, e não em cookie: o ACS é um POST vindo de outro site, e
        # `SameSite=Lax` não viaja em POST cross-site.
        sso.register_pending(identifier)
        self.send_response(HTTPStatus.FOUND)
        self.send_header(
            "Location",
            sso.saml_redirect_url(cfg_obj, sso.build_authn_request(cfg_obj, identifier)),
        )
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def receive_saml(self) -> None:
        """ACS: recebe a asserção do provedor e valida antes de emitir sessão.

        Não passa pela guarda de mesma origem, e não precisa: por definição este
        POST vem de outro site, e a autenticidade vem da assinatura XML e do
        `InResponseTo`, não do cabeçalho Origin.
        """
        if self.refused_as_embed() or self.sso_throttle():
            return
        config = self.sso_config()
        if not config:
            self.refuse_sso()
            return
        cfg_obj = sso._config_from(config) if isinstance(config, dict) else config
        if not cfg_obj.saml_is_on():
            self.refuse_sso()
            return

        # O corpo é lido AQUI, dentro do handler -- nunca no despacho, que roda
        # antes de qualquer decisão sobre quem está do outro lado.
        body = self.read_body()
        if body is None:
            return
        fields = parse_qs(body.decode("utf-8", errors="replace"))

        try:
            saml_response = (fields.get("SAMLResponse") or [""])[0]
            if not saml_response:
                raise sso.SSOFailure("POST no ACS sem SAMLResponse")
            identifier = sso.in_response_to(saml_response)
            if not sso.consume_pending(identifier):
                raise sso.SSOFailure("InResponseTo desconhecido, gasto ou fora do prazo")
            email = sso.process_saml_response(cfg_obj, saml_response, identifier)
            if not sso.email_allowed(email, cfg_obj):
                raise sso.SSOFailure("e-mail fora da lista de autorizados")
        except sso.SSOFailure as error:
            self.record_sso_failure(error)
            self.refuse_sso()
            return

        protection.clear_after_success(protection.sso_key(self.client_ip()))
        self.land_federated_session(email)

    def serve_saml_metadata(self) -> None:
        """Descrição do serviço, servida SÓ com sessão.

        Não aumenta a lista de rotas públicas: o operador baixa o arquivo
        autenticado e o entrega ao provedor, e não há pressa nenhuma nisso.
        """
        config = self.sso_config()
        if not config:
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        cfg_obj = sso._config_from(config) if isinstance(config, dict) else config
        if not cfg_obj.saml_is_on():
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        try:
            body = sso.sp_metadata(cfg_obj).encode("utf-8")
        except sso.SSOFailure:
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/xml; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.end_headers()
        self.write_body(body)

    def handle_sso_settings(self, fields: Dict[str, List[str]]) -> None:
        """Grava a configuração do acesso federado. Exige a senha local atual.

        Três trancas, e as três são necessárias: sessão (do `do_POST`), guarda
        de mesma origem (idem) e a SENHA LOCAL ATUAL, pedida aqui. A terceira
        existe porque quem sequestra uma sessão de oito horas poderia apontar o
        painel para um provedor hostil e se pôr na lista de autorizados --
        persistência permanente ganha com um cookie roubado.
        """
        lang = self.resolve_language()
        if not self.charge_attempt(self.client_ip()):
            return

        def field_name(name: str, default: str = "") -> str:
            vals = fields.get(name)
            if not vals:
                return default
            if "1" in vals:
                return "1"
            return (vals[-1] or "").strip()

        submitted_password = field_name("current_password") or field_name("local_password") or field_name("password")
        if not self.check_local_password(submitted_password):
            protection.record_failure(self.client_ip())
            self.redirect_to_dashboard("danger", translate("sso.wrong_password", lang))
            return

        if sso.disabled_by_environment():
            self.redirect_to_dashboard("warning", translate("sso.disabled_by_env", lang))
            return

        if field_name("disable"):
            sso.save(self.prefs_path(), {
                sso.KEY_PROVIDER: "",
                sso.KEY_OIDC_ENABLED: "0",
                sso.KEY_SAML_ENABLED: "0",
            })
            sso.forget_discoveries()
            self.redirect_to_dashboard("success", translate("sso.turned_off", lang))
            return

        enabled_val = field_name("enabled").lower()
        if "password_enabled" in fields:
            password_on = "1" if field_name("password_enabled") in ("1", "true", "on", "yes") else "0"
        else:
            password_on = "1"

        if "oidc_enabled" in fields:
            oidc_on = "1" if field_name("oidc_enabled") in ("1", "true", "on", "yes") else "0"
        elif enabled_val:
            oidc_on = "1" if enabled_val in ("oidc", "both", "all") else "0"
        else:
            oidc_on = "0"

        if "saml_enabled" in fields:
            saml_on = "1" if field_name("saml_enabled") in ("1", "true", "on", "yes") else "0"
        elif enabled_val:
            saml_on = "1" if enabled_val in ("saml", "both", "all") else "0"
        else:
            saml_on = "0"

        if enabled_val == "" and "oidc_enabled" not in fields and "saml_enabled" not in fields:
            oidc_on = "0"
            saml_on = "0"

        new_value = {
            "password_enabled": password_on,
            "oidc_enabled": oidc_on,
            "saml_enabled": saml_on,
            "base_url": field_name("base_url"),
            "issuer": field_name("issuer") or field_name("oidc_issuer"),
            "client_id": field_name("client_id") or field_name("oidc_client_id"),
            "scopes": field_name("scopes") or field_name("oidc_scopes") or sso.DEFAULT_SCOPES,
            "allowed_domains": field_name("allowed_domains"),
            "allowed_emails": field_name("allowed_emails"),
            "idp_entity_id": field_name("saml_idp_entity_id") or field_name("idp_entity_id"),
            "idp_sso_url": field_name("saml_idp_sso_url") or field_name("idp_sso_url"),
            "idp_cert": field_name("saml_idp_cert") or field_name("idp_cert"),
        }
        if oidc_on == "1" and saml_on == "1":
            new_value["enabled"] = "both"
        elif oidc_on == "1":
            new_value["enabled"] = "oidc"
        elif saml_on == "1":
            new_value["enabled"] = "saml"
        else:
            new_value["enabled"] = ""

        if new_value["enabled"] not in sso.PROVIDERS:
            self.redirect_to_dashboard("danger", translate("sso.save_failed", lang))
            return

        base_dir = self.sso_base_dir()
        new_secret = field_name("client_secret") or field_name("oidc_client_secret")
        if new_secret and not sso.secret_is_from_env():
            if not sso.write_secret(base_dir, new_secret):
                self.redirect_to_dashboard("danger", translate("sso.secret_failed", lang))
                return

        has_secret = bool(sso.read_secret(base_dir))
        if oidc_on == "1":
            problems = sso.config_problems(new_value, has_secret)
            if problems:
                self.redirect_to_dashboard(
                    "danger", " ".join(translate(key, lang) for key in problems)
                )
                return

        if saml_on == "1":
            problems = sso.saml_problems(new_value)
            if problems:
                self.redirect_to_dashboard(
                    "danger", " ".join(translate(key, lang) for key in problems)
                )
                return

        if password_on == "0" and oidc_on != "1" and saml_on != "1":
            self.redirect_to_dashboard("danger", translate("sso.at_least_one_auth", lang))
            return

        if not sso.save_config(self.prefs_path(), new_value):
            self.redirect_to_dashboard("danger", translate("sso.save_failed", lang))
            return

        sso.clear_discovery_cache()
        self._sso_config_cache = None
        get_logger().info("[SSO] configuração atualizada")
        self.redirect_to_dashboard("success", translate("sso.saved", lang))

    def handle_sso_test_oidc(self, body: bytes) -> None:
        if self.sso_throttle():
            return
        try:
            data = dict(json.loads(body.decode("utf-8", errors="replace")))
        except Exception:
            data = {}
        issuer = str(data.get("issuer") or "").strip()
        client_id = str(data.get("client_id") or "").strip()
        base_url = str(data.get("base_url") or "").strip()
        ok, msg = sso.check_oidc_connection(
            issuer, client_id, base_url=base_url, lang=self.resolve_language()
        )
        self.respond_json(
            json.dumps(legacy.connection_result(ok, msg), ensure_ascii=False).encode("utf-8")
        )

    def handle_sso_test_saml(self, body: bytes) -> None:
        if self.sso_throttle():
            return
        try:
            data = dict(json.loads(body.decode("utf-8", errors="replace")))
        except Exception:
            data = {}
        entity_id = str(data.get("saml_idp_entity_id") or data.get("idp_entity_id") or "").strip()
        sso_url = str(data.get("saml_idp_sso_url") or data.get("idp_sso_url") or "").strip()
        cert = str(data.get("saml_idp_cert") or data.get("idp_cert") or "").strip()
        base_url = str(data.get("base_url") or "").strip()
        ok, msg = sso.check_saml_connection(
            entity_id, sso_url, cert, base_url=base_url, lang=self.resolve_language()
        )
        self.respond_json(
            json.dumps(legacy.connection_result(ok, msg), ensure_ascii=False).encode("utf-8")
        )

    # -- preferências -------------------------------------------------------

    def prefs_path(self) -> str:
        """Banco de preferências próprio do sincronizador, nunca o do gateway."""
        return self.settings.get_prefs_path() if self.settings else ""

    def resolve_language(self) -> str:
        """Idioma em vigor: query param, cookie do navegador, SQLite, ou padrão (inglês)."""
        query = parse_qs(urlparse(self.path).query)
        if "lang" in query and query["lang"]:
            lang = normalize_language(query["lang"][0])
            if lang in LANGUAGES:
                return lang
        cookie_header = self.headers.get("Cookie", "")
        for part in cookie_header.split(";"):
            part = part.strip()
            if part.startswith("rtksync_lang="):
                lang = normalize_language(part.split("=", 1)[1])
                if lang in LANGUAGES:
                    return lang
        if self.settings:
            return normalize_language(
                get_preference(self.prefs_path(), "language", DEFAULT_LANGUAGE)
            )
        return DEFAULT_LANGUAGE

    # -- ações --------------------------------------------------------------

    def invalidate_caches(self) -> None:
        """Descarta o que foi memorizado para que a próxima renderização releia tudo.

        Sem isto, o resultado da sondagem ao gateway continuaria valendo por até
        GATEWAY_PROBE_TTL_SECONDS e o painel exibiria um estado anterior à ação
        que o operador acabou de disparar.
        """
        with _gateway_probe_lock:
            _gateway_probe_cache.clear()

    def handle_dashboard_action(self, route: str, fields: Dict[str, List[str]]) -> None:
        """Executa uma ação do painel e devolve o operador à página renderizada."""
        if route == "/actions/refresh":
            # Só recarrega a tela: zera o que foi memorizado e volta para a
            # página, que é montada de novo no servidor. Quem roda um ciclo é
            # "Sync now", que aponta para /acoes/cron -- dois botões vizinhos
            # parecendo fazer a mesma coisa faziam o operador escolher no escuro.
            self.invalidate_caches()
            self.redirect_to_dashboard(
                "info", translate("action.refreshed", self.resolve_language())
            )
        elif route == "/actions/cron":
            self.handle_cron_action()
        elif route == "/actions/language":
            self.handle_language(fields)
        elif route == "/actions/test-gateway":
            self.handle_gateway_test()
        elif route == "/actions/credentials":
            self.handle_credentials(fields)
        elif route == "/actions/sso":
            self.handle_sso_settings(fields)
        else:
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def handle_language(self, fields: Dict[str, List[str]]) -> None:
        """Grava o idioma escolhido, emite cookie e volta para a página anterior ou raiz."""
        chosen = normalize_language((fields.get("lang", [""])[0] or "").strip())
        if self.settings:
            set_preference(self.prefs_path(), "language", chosen)
        referer = self.headers.get("Referer", "")
        target = "/"
        if referer:
            try:
                parsed = urlparse(referer)
                # Só um caminho deste painel serve de destino. "//host/x" e
                # "/\host/x" o navegador lê como outro site, e um caminho sem
                # barra na frente nem é um caminho daqui.
                if parsed.path.startswith("/") and parsed.path[1:2] not in ("/", "\\"):
                    target = parsed.path
                    if parsed.query:
                        q = parse_qs(parsed.query)
                        q.pop("lang", None)
                        if q:
                            target += "?" + urlencode(q, doseq=True)
            except Exception:
                target = "/"

        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", target)
        secure = self.is_secure_connection()
        s = "; Secure" if secure else ""
        self.send_header(
            "Set-Cookie",
            f"rtksync_lang={chosen}; Path=/; Max-Age=31536000; SameSite=Lax{s}",
        )
        self.send_header("Content-Length", "0")
        self.end_headers()

    def handle_cron_action(self) -> None:
        """Dispara o agendador agora, registrando a execução no histórico dele.

        É a ÚNICA rota que roda um ciclo sob demanda. Havia também
        `/acoes/sincronizar`, que fazia exatamente o mesmo trabalho por fora do
        agendador: dois botões para a mesma ação, e o ciclo disparado pelo
        primeiro não aparecia no histórico que a tela mostra.
        """
        lang = self.resolve_language()
        if not self.cron_scheduler:
            self.redirect_to_dashboard("warning", translate("cron.unavailable", lang))
            return
        try:
            entry = self.cron_scheduler.trigger_now() or {}
        except Exception as error:
            self.redirect_to_dashboard("danger", translate("cron.failed", lang, error=error))
            return
        # O ciclo mexe no estado do gateway: o que ficou memorizado antes dele
        # deixaria a tela mostrando o mundo anterior ao clique.
        self.invalidate_caches()
        # A cycle that failed inspected nothing worth counting: say why.
        if not entry.get("success", True) and entry.get("error"):
            reason = in_language(entry["error"], lang)
            self.redirect_to_dashboard("warning", translate("cron.failed", lang, error=reason))
            return
        self.redirect_to_dashboard(
            "success" if entry.get("success", True) else "warning",
            translate(
                "action.cron_ran",
                lang,
                duration=entry.get("durationMs", 0),
                inspected=entry.get("totalInspected", 0),
                # O nome do campo ainda muda entre os irmãos -- `findingsCount`
                # de um lado, `refreshedCount` do outro. Unificá-lo é trabalho
                # do `cron.py`, não daqui.
                findings=entry.get("findingsCount", entry.get("refreshedCount", 0)),
            ),
        )

    def handle_gateway_test(self) -> None:
        """Sonda o gateway agora, sem esperar o que estava memorizado expirar."""
        lang = self.resolve_language()
        self.invalidate_caches()
        online = self.probe_gateway()
        self.redirect_to_dashboard(
            "success" if online else "danger",
            f'{translate("gateway.title", lang)}: '
            f'{"ONLINE" if online else translate("gateway.no_response", lang)}',
        )

    def save_credentials(self, user: str, password: str) -> bool:
        # Um nome que a sessão leria como de single sign-on (`sso:<e-mail>`)
        # seria conferido contra a allowlist e recusado a cada pedido.
        if not sso.federated_session_still_valid(user, None):
            return False
        with session.CREDENTIALS_LOCK:
            if not self.settings or not self.settings.update_auth_credentials(user, password):
                return False
            session.invalidate_sessions()
            return True

    def requires_current_password(self) -> bool:
        """Trocar a senha pede a atual a toda sessão, menos à de recuperação.

        A credencial de recuperação é o "esqueci a senha": não há e-mail, e quem a
        tem já provou o que a senha atual provaria. Quem veio por Basic mandou a
        senha neste mesmo pedido.
        """
        return self.current_session is not None and not self.current_session.recovery

    def current_password_matches(self, current_password: str, refusal: Callable[[], None]) -> bool:
        """True quando a troca pode seguir; senão já respondeu (429 ou `recusa`)."""
        if not self.requires_current_password():
            return True
        address = self.client_ip()
        if not self.charge_attempt(address):
            return False
        if self.check_local_password(current_password):
            protection.clear_after_success(address)
            return True
        protection.record_failure(address)
        get_logger().warning("[LOGIN] senha atual errada na troca de senha, de %s", address)
        refusal()
        return False

    def handle_credentials(self, fields: Dict[str, List[str]]) -> None:
        """Troca usuário e senha do painel, com a política de força inteira."""
        lang = self.resolve_language()
        user = (fields.get("user", [""])[0] or "").strip()
        password = (fields.get("password", [""])[0] or "").strip()

        # Todas as regras violadas de uma vez: uma por tentativa faria o
        # operador descobrir a política aos poucos.
        problems = self.settings.check_password_strength(password) if self.settings else []
        if problems:
            self.redirect_to_dashboard(
                "danger", " ".join(translate(key, lang) for key in problems)
            )
            return
        if self.settings and getattr(self.settings, "dashboard_auth_from_env", False):
            # O mesmo texto do modal, sem a marcação: o aviso é escapado antes
            # de ir para a tela, e as etiquetas <code> apareceriam cruas ali.
            self.redirect_to_dashboard("warning", strip_markup(translate("auth.env_managed", lang)))
            return
        if not self.current_password_matches(
            fields.get("current_password", [""])[0],
            lambda: self.redirect_to_dashboard("danger", translate("sso.wrong_password", lang)),
        ):
            return
        if self.save_credentials(user, password):
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header("Location", "/credentials-updated")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.redirect_to_dashboard("danger", translate("auth.save_failed", lang))

    # -- gateway ------------------------------------------------------------

    def probe_gateway(self) -> bool:
        """Sonda o gateway com cache: o resultado vale por GATEWAY_PROBE_TTL_SECONDS.

        Quem faz a pergunta é o `gateway.py`, que sabe o endereço e o que conta
        como "respondeu" NESTE gateway. Aqui fica só o cache -- e ele é comum
        aos três, porque o /healthz é chamado a cada 15s pelo Docker e sem cache
        cada chamada pagaria uma requisição de saída de até 3s, estourando o
        timeout do probe.
        """
        target = self.gateway_url()
        if not target:
            return True

        now = time.time()
        with _gateway_probe_lock:
            measured_at, result = _gateway_probe_cache.get(target, (0.0, None))
            if result is not None and (now - measured_at) < GATEWAY_PROBE_TTL_SECONDS:
                return result

        start = time.time()
        responded = self.check_gateway_reachable(target)
        _gateway_probe_measures.setdefault(target, {})["latencyMs"] = int((time.time() - start) * 1000)

        with _gateway_probe_lock:
            _gateway_probe_cache[target] = (time.time(), responded)
        return responded

    def gateway_url(self) -> str:
        """Endereço do gateway que este painel acompanha."""
        target = getattr(self.engine.client, "base_url", "") if self.engine else ""
        return target or (self.settings.litellm_url if self.settings else "")

    def check_gateway_reachable(self, target: str) -> bool:
        """Pergunta ao `gateway.py` se o gateway respondeu. A regra é dele."""
        try:
            return bool(self.engine and self.engine.client.health())
        except Exception:
            return False

    def db_counts(self) -> Dict[str, int]:
        """Este irmão não tem banco próprio: o estado vive no gateway."""
        return {}

    # -- renderização -------------------------------------------------------

    @classmethod
    def execute_cycle(cls) -> Dict[str, Any]:
        """Roda um ciclo, guarda o resultado e descarta a sondagem memorizada.

        É esta função, e não `engine.sync_all`, que o agendador recebe: a tela lê
        esta memória. A sondagem guardada antes do ciclo pode desmentir o que ele
        acabou de ler, e o `/healthz` seguia em 200 por 30 s com a chave recusada.
        """
        with cls._lock:
            cls.last_cycle = cls.engine.sync_all() if cls.engine else {}
            with _gateway_probe_lock:
                _gateway_probe_cache.clear()
            return cls.last_cycle

    def run_cycle(self) -> Dict[str, Any]:
        return DashboardHandler.execute_cycle()

    def collect_dashboard_state(self) -> Dict[str, Any]:
        """Lê tudo o que a página precisa. Roda no servidor: a master key nunca sai daqui."""
        state = DashboardHandler.last_cycle or self.run_cycle()

        keys: List[Any] = []
        models: List[Any] = []
        combos: List[Dict[str, Any]] = []
        team_aliases: Dict[str, str] = {}
        catalog_state = "ok"
        live: Dict[str, int] = {}  # totals of the tables that could be read now
        if self.engine:
            try:
                keys = [VirtualKeyRecord(k) for k in self.engine.client.list_keys()]
                live["keys"] = len(keys)
            except Exception:
                keys = []
            try:
                models = [RegisteredModelRecord(m) for m in self.engine.client.list_models()]
            except Exception:
                # Lista vazia sem motivo fazia a tela dizer que o gateway
                # respondeu -- justamente quando ele nao respondeu.
                models = []
                catalog_state = "unreachable"
            # O apelido do time NÃO vem no /key/list (o campo existe na
            # serialização e chega sempre nulo). A única fonte é o /team/list,
            # e é por isso que esta leitura existe: sem ela a tabela mostraria
            # o UUID cru ao lado de um achado de limite que cita o apelido.
            try:
                team_aliases = {
                    str(t["team_id"]): str(t.get("team_alias") or t["team_id"])
                    for t in self.engine.client.list_teams()
                    if t.get("team_id")
                }
                live["teams"] = len(team_aliases)
            except Exception:
                # Rota indisponível não pode derrubar a página: sem o mapa a
                # célula volta ao UUID, que é o comportamento de antes.
                team_aliases = {}
            # Combos de resiliência = fallbacks do roteador. Gateway antigo não
            # tem `/router/settings`, e o cliente já devolve vazio nesse caso;
            # o `except` cobre o resto (cliente sem o método, rede caindo no
            # meio) para que o cartão fique vazio em vez de sumir.
            try:
                combos = fallback_combos(self.engine.client.router_settings())
                live["combos"] = len(combos)
            except Exception:
                combos = []

        details = state.get("details") or []
        # O estado do modelo só existe quando a validação viva está ligada; a
        # tabela mostra travessão onde não houve veredito, em vez de inventar um.
        model_states = {
            d.get("model_id") or d.get("name"): d.get("status")
            for d in details
            if d.get("kind") == "model" and d.get("status")
        }

        online = self.probe_gateway()
        measured = _gateway_probe_measures.get(self.gateway_url(), {})

        return {
            # As conexões não têm rota própria no gateway: elas SÃO os destinos
            # declarados pelos modelos, agrupados por (provedor, api_base).
            "connections": group_connections(models),
            "combos": combos,
            "keys": keys,
            "models": models,
            "modelsState": catalog_state,
            "unread": {"keys", "combos"}.difference(live) if self.engine else set(),
            "team_aliases": team_aliases,
            "model_states": model_states,
            "findings": [d for d in details if d.get("kind") == "limit"],
            "counters": card_counters(state, live),
            "cron": self.cron_scheduler.get_status() if self.cron_scheduler else {"active": False},
            "gateway": {
                "url": self.gateway_url(),
                "online": online,
                "statusCode": measured.get("statusCode", 200) if online else 0,
                "latencyMs": measured.get("latencyMs", 0),
            },
        }

    def serve_dashboard(self, query: Dict[str, List[str]]) -> None:
        """Renderiza a página inteira no servidor, com os dados já embutidos."""
        state = localized(self.collect_dashboard_state(), self.resolve_language())

        flash = None
        notice = (query.get("notice", [""])[0] or "").strip()
        if notice:
            flash = {"message": notice, "tone": (query.get("tone", ["info"])[0] or "info").strip()}

        current_user, is_default, auth_from_env, refresh_margin = "admin", False, False, 900
        if self.settings:
            current_user = self.authenticated_user or self.settings.dashboard_user
            is_default = self.settings.is_default_password()
            auth_from_env = getattr(self.settings, "dashboard_auth_from_env", False)
            refresh_margin = self.settings.refresh_margin

        content = render_dashboard(
            keys=state["keys"],
            models=state["models"],
            connections=state.get("connections") or [],
            combos=state.get("combos") or [],
            team_aliases=state.get("team_aliases") or {},
            model_states=state["model_states"],
            models_state=state.get("modelsState", "ok"),
            unread=state.get("unread", ()),
            findings=state["findings"],
            counters=state["counters"],
            cron=state["cron"],
            proxy=state["gateway"],
            current_user=current_user,
            is_default_password=is_default,
            refresh_margin=refresh_margin,
            auth_from_env=auth_from_env,
            asks_current_password=self.requires_current_password(),
            flash=flash,
            query=query,
            lang=self.resolve_language(),
            sso=self.sso_config(),
        ).encode("utf-8")

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        # A página carrega dados vivos: nunca pode vir do cache do navegador.
        self.send_header("Cache-Control", "no-store, must-revalidate")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.write_body(content)

    def serve_api_status(self) -> None:
        """Projeção explícita: só os campos que o painel realmente consome.

        Nenhum token, nenhuma chave de provedor -- só contagens.
        """
        state = DashboardHandler.last_cycle or {}
        payload = {
            "status": "online",
            "gatewayReachable": self.probe_gateway() if self.gateway_url() else None,
            "gatewayUrl": self.gateway_url(),
            "currentUser": self.authenticated_user or "admin",
            "isDefaultPassword": self.settings.is_default_password() if self.settings else False,
            "timestamp": state.get("timestamp"),
            **status_counters(state),
            "summary": state.get("summary", {}),
        }
        self.respond_json(json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))


def start_web(settings: Settings, engine: Any) -> QuietThreadingHTTPServer:
    """Sobe o painel numa thread própria e devolve o servidor.

    O agendador é criado sempre, mesmo com `CRON_ENABLED=0`: só assim o botão
    "Sync now" continua funcionando e o histórico existe para ser lido. O que a
    flag controla é o laço automático, não a existência do agendador.
    """
    DashboardHandler.settings = settings
    DashboardHandler.engine = engine

    scheduler = CronScheduler(
        sync_callback=DashboardHandler.execute_cycle,
        interval_seconds=settings.cron_interval,
        name=f"{PRODUCT_NAME}-CronScheduler",
    )
    DashboardHandler.cron_scheduler = scheduler

    server = QuietThreadingHTTPServer((settings.web_host, settings.web_port), DashboardHandler)
    # Pendurado no servidor para que quem o desligar (CLI, teste) também consiga
    # parar o agendador: são o mesmo ciclo de vida.
    server.cron_scheduler = scheduler
    # E o ciclo do painel fica alcançável de fora: com o agendador desligado
    # (`CRON_ENABLED=0`) quem roda os ciclos é o laço do CLI, e chamar
    # `engine.sync_all` direto de lá deixaria a tela presa no primeiro resultado.
    server.execute_cycle = DashboardHandler.execute_cycle
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    # Depois do bind: com a porta ocupada, `start_web` levanta e ninguém ficaria
    # com um agendador órfão inspecionando o gateway em segundo plano.
    if settings.cron_enabled:
        scheduler.start()
    return server

