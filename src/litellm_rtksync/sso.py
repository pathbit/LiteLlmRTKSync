"""Entrada federada no painel: OIDC e SAML2, UM provedor por vez.

O painel continua tendo a porta de sempre — usuário e senha locais, mais a
credencial de recuperação. O SSO é uma porta A MAIS, nunca a única: se o
provedor de identidade cair, quem tem a senha local entra do mesmo jeito, e
`SSO_DISABLED=1` desliga tudo sem tocar no banco.

Três gavetas, separadas por sensibilidade:

1. **O que não é segredo** vai no SQLite de preferências, com o prefixo `sso.`
   — é a mesma tabela onde já moram o idioma e o usuário do painel.
2. **O segredo do cliente OIDC** vai num arquivo 0600 ao lado da credencial de
   recuperação, NUNCA no SQLite. Sem disco gravável o SSO não liga: ligar sem
   segredo seria anunciar uma porta que não abre.
3. **O ambiente vence**: `OIDC_CLIENT_SECRET` tem precedência sobre o arquivo, e
   quando é ele quem manda a tela trava o campo, como já acontece com
   `DASHBOARD_PASSWORD`.

Por que não cifrar o segredo no banco: cifra reversível precisa de chave, e a
chave ficaria num arquivo ao lado do próprio banco, no mesmo volume. O modelo de
ataque é idêntico ao do arquivo 0600 puro, com o custo de uma AEAD artesanal —
a imagem não tem `cryptography`. A proteção real aqui é a permissão e o
isolamento do volume; dizer "cifrado em repouso" com a chave ao lado é teatro.

Sobre a assinatura do `id_token`: ela NÃO é verificada localmente, e isso é
escolha, não atalho. O token chega pelo canal direto entre este processo e o
`token_endpoint`, sobre TLS com certificado verificado e com o cliente
autenticado — o caso que a OIDC Core 3.1.3.7, item 6, dispensa de verificação.
A alternativa exigiria escrever PKCS#1 v1.5 à mão, porque a biblioteca padrão
não verifica RSA e a imagem não tem `cryptography`; é exatamente na conferência
de padding que essas implementações falham em silêncio, aceitando assinatura
forjada. Em troca, o `sub` é ancorado no `userinfo_endpoint`, que só responde a
quem apresenta o `access_token` recebido na mesma troca.
"""

import base64
import hashlib
import hmac
import http.client
import json
import logging
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

from .i18n import DEFAULT_LANGUAGE, translate

# A descoberta é o único passo do fluxo que fala com o provedor sem ninguém
# esperando na frente da tela: quando ela falha, o botão some do login e o
# motivo não chega a lugar nenhum se não for registrado aqui.
_log = logging.getLogger(__name__)

# -- chaves de configuração --------------------------------------------------
#
# Prefixo `sso.` no MESMO banco de preferências do idioma e do usuário do
# painel. Nada aqui é segredo: são endereços públicos e uma lista de quem pode
# entrar.
KEY_PROVIDER = "sso.enabled"
KEY_PASSWORD_ENABLED = "auth.password_enabled"
KEY_OIDC_ENABLED = "sso.oidc.enabled"
KEY_SAML_ENABLED = "sso.saml.enabled"
KEY_BASE_URL = "sso.base_url"
KEY_OIDC_ISSUER = "sso.oidc.issuer"
KEY_OIDC_CLIENT_ID = "sso.oidc.client_id"
KEY_OIDC_SCOPES = "sso.oidc.scopes"
KEY_SAML_IDP_ENTITY_ID = "sso.saml.idp_entity_id"
KEY_SAML_IDP_SSO_URL = "sso.saml.idp_sso_url"
KEY_SAML_IDP_CERT = "sso.saml.idp_cert"
KEY_ALLOWED_DOMAINS = "sso.allowed_domains"
KEY_ALLOWED_EMAILS = "sso.allowed_emails"
KEY_UPDATED_AT = "sso.updated_at"

SECRET_FILE = ".sso_client_secret"
# Os nomes das duas variáveis de ambiente. Eles aparecem escritos por extenso
# em `os.environ.get` logo abaixo, e não como constante: a guarda que confere se
# o `.env.example` documenta tudo o que o código lê varre a fonte atrás do
# literal, e uma constante a deixaria cega justamente para a variável que
# carrega um segredo. A repetição é deliberada, e o teste de SSO compara as duas
# formas.
SECRET_ENV_VAR = "OIDC_CLIENT_SECRET"
KILL_SWITCH_ENV_VAR = "SSO_DISABLED"

# Os dois tempos de espera do fluxo, nomeados.
# Espalhados como `5.0` e `10.0` no meio das chamadas, eles são a primeira coisa
# que alguém esquece de rever — e um pedido sem limite pendura a thread que
# serve o painel até o provedor devolver algo.
DISCOVERY_TIMEOUT = 5.0
TIMEOUT_TOKEN = 10.0

# Os endereços que não põem um byte na rede.
# Declarados como conjunto, e não embutidos na checagem, porque é esta lista que
# define a ÚNICA exceção ao HTTPS obrigatório.
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}

DEFAULT_SCOPES = "openid email profile"

# Caminhos das rotas. Ficam aqui para que a configuração, a tela e o servidor
# nunca discordem sobre qual é a URL de retorno registrada no provedor.
ROUTE_OIDC_START = "/sso/oidc/start"
ROUTE_OIDC_CALLBACK = "/sso/oidc/callback"
ROUTE_SAML_START = "/sso/saml/start"
ROUTE_SAML_ACS = "/sso/saml/acs"
ROUTE_SAML_METADATA = "/sso/saml/metadata"

# Tolerância de relógio do `iat`. Container com hora fora do lugar derruba todo
# o fluxo, e o sintoma parece "SSO quebrado" em vez de "relógio errado".
CLOCK_SKEW = 300

# Descoberta: uma leitura por hora, por processo. A FALHA também é guardada,
# por um minuto: a tela de login pergunta ao emissor para saber se desenha o
# botão, e sem esse negativo curto cada carregamento da tela com o provedor
# fora do ar pagaria o tempo de espera inteiro -- a página que tem de
# continuar de pé quando o provedor cai seria a primeira a parar.
DISCOVERY_TTL = 3600
DISCOVERY_FAILURE_TTL = 60

# Conjunto de pendentes do SAML: dez minutos e teto duro. `/sso/saml/iniciar` é
# pública, e estado de servidor criado por rota pública sem teto é consumo de
# memória ilimitado à distância de um laço `while true`.
PENDING_TTL = 600
PENDING_LIMIT = 500

_lock = threading.Lock()
_discoveries: Dict[str, Tuple[float, Optional[dict]]] = {}
_pending: Dict[str, float] = {}
_consumed_assertions: Dict[str, float] = {}


class SSOFailure(Exception):
    """Falha de qualquer passo do fluxo federado.

    O motivo fica AQUI, para o log interno. A tela recebe sempre a mesma
    mensagem genérica: distinguir "state trocado" de "e-mail fora da lista"
    conta ao atacante em que ponto do fluxo ele parou.

    O motivo também fica em `detalhe`, e não só no texto da exceção: quem
    escreve no log pede `erro.detalhe` sem depender de `str(erro)`, que muda de
    forma no dia em que alguém acrescentar um argumento à exceção.
    """

    # `detail` is positional only, so a catalog placeholder may carry the same name.
    def __init__(self, detail: str, /, key: str = "", **params: Any):
        super().__init__(detail)
        self.detail = detail
        # Catalog key and placeholders, for the reasons "Test connection" shows on screen.
        self.key = key
        self.params = params


# ---------------------------------------------------------------------------
# Ambiente
# ---------------------------------------------------------------------------

def disabled_by_environment() -> bool:
    """`SSO_DISABLED=1` vence o banco, sem tocar no SQLite.

    É o interruptor de emergência: quando o provedor cai e o painel está atrás
    de um túnel, subir o container com a variável devolve o formulário local.
    O padrão é "0" de propósito -- o auxiliar `_flag` do config assume "1" e
    usá-lo aqui desligaria o SSO em toda instalação.
    """
    return os.environ.get("SSO_DISABLED", "0").strip().lower() in (
        "1", "true", "yes", "on", "sim",
    )


def secret_from_environment() -> str:
    return os.environ.get("OIDC_CLIENT_SECRET", "").strip()


def _read_secret_value(path: str) -> Tuple[str, bool]:
    """Devolve (segredo, veio_do_ambiente). Ambiente primeiro, depois o arquivo.

    É esta função, e nunca o nome público abaixo, que o resto do módulo chama.
    No fim do arquivo cada painel liga as suas rotas ao módulo, e lá
    `ler_segredo` pode ter outra assinatura -- a de quem ainda passa o
    DIRETÓRIO em vez do caminho. Chamar daqui o nome público faria o núcleo
    enxergar a versão de quem ligou por último.
    """
    secret_from_env = secret_from_environment()
    if secret_from_env:
        return secret_from_env, True
    if path and os.path.isdir(path):
        path = os.path.join(path, SECRET_FILE)
    if path and os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as file_path:
                return file_path.read().strip(), False
        except OSError:
            # Sem leitura equivale a "não há segredo": o SSO não liga, e o
            # formulário local continua de pé.
            return "", False
    return "", False


def read_secret(path: str) -> Tuple[str, bool]:
    """O mesmo que `_le_segredo`. É este o nome que as rotas chamam."""
    return _read_secret_value(path)


def write_secret(path: str, value: str) -> bool:
    """Grava o segredo com modo 0600, como a credencial de recuperação."""
    if not path:
        return False
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        # 0600: só o dono do processo lê o segredo do cliente.
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as file_path:
            file_path.write(value)
        return True
    except OSError:
        # Sem disco gravável o SSO NÃO liga. Ligar sem segredo seria desenhar
        # na tela de login um botão que nunca abre.
        return False


def delete_secret(path: str) -> None:
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Configuração
# ---------------------------------------------------------------------------

def split_list(value: str) -> Tuple[str, ...]:
    """Divide uma lista separada por vírgula, em minúsculas e sem vazios.

    O `@` da frente cai: quem cadastra um domínio costuma escrever
    `@empresa.com`, e uma entrada que nunca casa é pior que um erro -- ela liga
    o SSO com uma lista que não autoriza ninguém e não diz por quê.
    """
    return tuple(
        part.strip().lower().lstrip("@") for part in (value or "").split(",")
        if part.strip()
    )


@dataclass
class SSOConfig:
    """O que o painel sabe sobre o provedor. Nenhum segredo mora aqui."""

    provider: str = ""
    oidc_enabled: bool = False
    saml_enabled: bool = False
    password_enabled: bool = True
    base_url: str = ""
    issuer: str = ""
    client_id: str = ""
    scopes: str = DEFAULT_SCOPES
    idp_entity_id: str = ""
    idp_sso_url: str = ""
    idp_cert: str = ""
    domains: Tuple[str, ...] = ()
    emails: Tuple[str, ...] = ()
    updated_at: str = ""
    has_secret: bool = False
    secret_is_from_env: bool = False
    disabled_in_env: bool = False

    # -- estado -------------------------------------------------------------

    def has_allowlist(self) -> bool:
        """Allowlist vazia significa que toda conta do provedor entraria."""
        return bool(self.domains or self.emails)

    def oidc_is_on(self) -> bool:
        if self.disabled_in_env:
            return False
        if not self.provider or self.provider in ("0", "none", "off", "false", "disabled"):
            return False
        if not self.oidc_enabled and self.provider not in ("oidc", "both", "all"):
            return False
        if not self.base_url or not self.has_allowlist():
            return False
        return bool(self.issuer and self.client_id and self.has_secret)

    def saml_is_on(self) -> bool:
        if self.disabled_in_env:
            return False
        if not self.provider or self.provider in ("0", "none", "off", "false", "disabled"):
            return False
        if not self.saml_enabled and self.provider not in ("saml", "both", "all"):
            return False
        if not self.base_url or not self.has_allowlist():
            return False
        return bool(
            self.idp_entity_id
            and self.idp_sso_url
            and self.idp_cert
            and saml_available()
        )

    def is_on(self) -> bool:
        """Só liga com configuração COMPLETA. Meia configuração fica desligada."""
        return self.oidc_is_on() or self.saml_is_on()

    def password_is_on(self) -> bool:
        """A senha local sempre pode ser usada se o SSO estiver desligado no ambiente
        ou se nenhum provedor federado estiver ativo (salvaguarda contra lockout)."""
        if self.disabled_in_env:
            return True
        if not self.is_on():
            return True
        return self.password_enabled

    # -- endereços ----------------------------------------------------------
    #
    # TODOS derivam de `base_url`, jamais do cabeçalho `Host`. Host é escolhido
    # pelo cliente, e derivar dali a URL de retorno é a definição de
    # redirect_uri aberto: o atacante decide para onde o `code` é entregue.

    def callback_url(self) -> str:
        return self.base_url.rstrip("/") + ROUTE_OIDC_CALLBACK

    def acs_url(self) -> str:
        return self.base_url.rstrip("/") + ROUTE_SAML_ACS

    def entity_id(self) -> str:
        return self.base_url.rstrip("/") + ROUTE_SAML_METADATA

    def entry_route(self) -> str:
        if self.oidc_is_on():
            return ROUTE_OIDC_START
        return ROUTE_SAML_START if self.saml_is_on() else ROUTE_OIDC_START

    def oidc_name(self) -> str:
        if not self.issuer:
            return "OIDC"
        target = urllib.parse.urlsplit(self.issuer)
        return target.hostname or self.issuer

    def saml_name(self) -> str:
        origin = self.idp_sso_url or self.idp_entity_id
        if not origin:
            return "SAML 2.0"
        target = urllib.parse.urlsplit(origin)
        return target.hostname or origin

    def provider_name(self) -> str:
        """Como o botão da tela de login chama o provedor."""
        if self.oidc_is_on():
            return self.oidc_name()
        if self.saml_is_on():
            return self.saml_name()
        origin = self.issuer or self.idp_sso_url or self.idp_entity_id
        target = urllib.parse.urlsplit(origin or "")
        return target.hostname or (origin or "")


def load(prefs_path: str, secret_path: str) -> SSOConfig:
    """Lê a configuração do banco de preferências e o estado do segredo."""
    from .prefs import get_preference

    def read(key: str, default: str = "") -> str:
        return (get_preference(prefs_path, key, default) or "").strip()

    secret, secret_from_env = _read_secret_value(secret_path)
    prov = read(KEY_PROVIDER).lower()
    if prov in ("", "0", "none", "off", "false", "disabled"):
        oidc_on = False
        saml_on = False
    else:
        oidc_on = read(KEY_OIDC_ENABLED, "1" if prov in ("oidc", "both", "all") else "0") == "1"
        saml_on = read(KEY_SAML_ENABLED, "1" if prov in ("saml", "both", "all") else "0") == "1"
    password_on = read(KEY_PASSWORD_ENABLED, "1") != "0"

    return SSOConfig(
        provider=prov,
        oidc_enabled=oidc_on,
        saml_enabled=saml_on,
        password_enabled=password_on,
        base_url=read(KEY_BASE_URL),
        issuer=read(KEY_OIDC_ISSUER).rstrip("/"),
        client_id=read(KEY_OIDC_CLIENT_ID),
        scopes=read(KEY_OIDC_SCOPES) or DEFAULT_SCOPES,
        idp_entity_id=read(KEY_SAML_IDP_ENTITY_ID),
        idp_sso_url=read(KEY_SAML_IDP_SSO_URL),
        idp_cert=read(KEY_SAML_IDP_CERT),
        domains=split_list(read(KEY_ALLOWED_DOMAINS)),
        emails=split_list(read(KEY_ALLOWED_EMAILS)),
        updated_at=read(KEY_UPDATED_AT),
        has_secret=bool(secret),
        secret_is_from_env=secret_from_env,
        disabled_in_env=disabled_by_environment(),
    )


def save(prefs_path: str, fields: Dict[str, str]) -> bool:
    """Grava as chaves `sso.*` informadas, juntas. Devolve False se o disco recusar."""
    from .prefs import set_preferences

    moment = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return set_preferences(prefs_path, {**fields, KEY_UPDATED_AT: moment})


def email_allowed(email: str, config: Any) -> bool:
    """Allowlist OBRIGATÓRIA: e-mail exato, ou domínio inteiro.

    Sem ela, "entrar com Google" significa que toda conta Google do planeta
    entra no painel. Por isso a lista vazia não é "sem filtro": é o painel
    recusando ligar o SSO.
    """
    if isinstance(config, dict):
        config = _config_from(config)
    target = (email or "").strip().lower()
    if not target or "@" not in target or not config.has_allowlist():
        return False
    if target in config.emails:
        return True
    return target.rsplit("@", 1)[1] in config.domains


# Como o nome de quem entrou pelo provedor fica gravado no cookie de sessão.
FEDERATED_SESSION_PREFIX = "sso:"


def federated_session_still_valid(user: str, config: Any) -> bool:
    """Quem entrou pelo provedor só segue dentro enquanto ainda entraria.

    O cookie é assinado e vale por horas. Sem esta conferência a cada pedido,
    tirar alguém da allowlist ou desligar o acesso federado só valia para a
    entrada seguinte: o cookie já emitido continuava abrindo o painel.

    Sessão local (sem o prefixo, ou com algo depois dele que não é um e-mail)
    não é assunto daqui: devolve True.
    """
    name = str(user or "")
    if not name.startswith(FEDERATED_SESSION_PREFIX):
        return True
    email = name[len(FEDERATED_SESSION_PREFIX):]
    if "@" not in email:
        return True
    if config is None:
        return False
    if isinstance(config, dict):
        config = _config_from(config)
    return bool(config.is_on()) and email_allowed(email, config)


# ---------------------------------------------------------------------------
# Transporte
# ---------------------------------------------------------------------------

def _secure_transport(url: str) -> bool:
    """HTTPS sempre, com a única exceção do loopback.

    O contexto TLS é o padrão da biblioteca, que VERIFICA o certificado. A
    exceção do loopback existe porque um provedor de teste em `127.0.0.1` nunca
    põe um byte na rede — e é assim que a suíte exercita o fluxo inteiro sem
    depender da internet.
    """
    parts = urllib.parse.urlsplit(url or "")
    if parts.scheme == "https":
        return True
    return parts.scheme == "http" and parts.hostname in LOOPBACK_HOSTS


def _is_loopback(url: str) -> bool:
    return urllib.parse.urlsplit(url or "").hostname in LOOPBACK_HOSTS


class _ContainedRedirect(urllib.request.HTTPRedirectHandler):
    """Segue um 3xx só quando isso não entrega nada a ninguém.

    O `urllib` reenvia os cabeçalhos ao destino de um redirecionamento, o
    `Authorization` inclusive: seguir com o segredo do cliente ou com o
    access_token entregaria a credencial ao host que a resposta apontou. E um
    destino sem TLS tiraria da conversa a garantia que `_transporte_seguro`
    conferiu só no primeiro endereço. E um provedor de fora não manda o painel
    para o que escuta no loopback dele. Em todos esses casos o 3xx volta como erro.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.data is not None or req.has_header("Authorization"):
            return None
        if not _secure_transport(newurl):
            return None
        if _is_loopback(newurl) and not _is_loopback(req.full_url):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


# O envio de `_pedir`: o mesmo do `urlopen`, com o redirecionamento contido.
_OPENER = urllib.request.build_opener(_ContainedRedirect).open


def _http_request(url: str, data: Optional[bytes] = None,
           headers: Optional[Dict[str, str]] = None,
           timeout: float = TIMEOUT_TOKEN) -> dict:
    """Uma chamada HTTP que devolve JSON, ou levanta FalhaDeSSO."""
    if not _secure_transport(url):
        raise SSOFailure(f"endereco sem TLS fora do loopback: {url}")
    request = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with _OPENER(request, timeout=timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as error:
        try:
            error.close()
        except Exception:
            pass
        if 300 <= error.code < 400:
            raise SSOFailure(
                f"o provedor redirecionou (HTTP {error.code}) e o redirecionamento não foi seguido",
                key="sso.test_provider_redirected", code=error.code,
            ) from error
        raise SSOFailure(f"falha ao falar com o provedor: {error}",
                         key="sso.test_provider_unreachable", detail=str(error)) from error
    except (urllib.error.URLError, OSError) as error:
        raise SSOFailure(f"falha ao falar com o provedor: {error}",
                         key="sso.test_provider_unreachable", detail=str(error)) from error
    except http.client.HTTPException as error:
        # Linha de status que não é HTTP, ou corpo cortado antes do fim: sem
        # isto a volta do provedor morria num traceback, e a pessoa via a
        # conexão cair em vez da página de falha. Só o tipo: o texto é o que o
        # outro lado mandou.
        raise SSOFailure(
            f"o provedor respondeu algo que não é HTTP ({type(error).__name__})",
            key="sso.test_provider_not_http", kind=type(error).__name__,
        ) from error
    except ValueError as error:
        # Só o tipo. Este erro nasce antes da rede, ao montar o pedido, e o
        # texto dele cita o cabeçalho recusado: o `Authorization` inteiro, com o
        # access_token, ia parar na linha `[SSO]` do log.
        raise SSOFailure(
            f"falha ao falar com o provedor: pedido não montado ({type(error).__name__})",
            key="sso.test_provider_bad_request", kind=type(error).__name__,
        ) from error
    try:
        document = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as error:
        raise SSOFailure("o provedor respondeu algo que não é JSON",
                         key="sso.test_provider_not_json") from error
    if not isinstance(document, dict):
        raise SSOFailure("o provedor respondeu JSON que não é um objeto",
                         key="sso.test_provider_not_object")
    return document


def discover(issuer: str, now: Optional[float] = None) -> dict:
    """Documento de descoberta do issuer, com cache de uma hora por processo.

    Levanta FalhaDeSSO por qualquer motivo -- inclusive por um que acabou de
    acontecer: a falha fica memorizada por um minuto, e dentro dessa janela a
    resposta sai daqui sem pôr um byte na rede.
    """
    issuer = (issuer or "").rstrip("/")
    if not issuer:
        raise SSOFailure("issuer não configurado")
    if not _secure_transport(issuer):
        raise SSOFailure("issuer sem TLS fora do loopback")
    now = now if now is not None else time.time()
    with _lock:
        stored = _discoveries.get(issuer)
        if stored and stored[0] > now:
            if stored[1] is None:
                raise SSOFailure("a descoberta falhou há pouco e ainda está memorizada")
            return stored[1]

    try:
        document = _http_request(
            issuer + "/.well-known/openid-configuration", timeout=DISCOVERY_TIMEOUT
        )

        # Defesa contra mix-up: o documento tem de se declarar do MESMO issuer
        # que está configurado aqui. Sem esta conferência, um provedor hostil
        # que responda pelo endereço configurado pode se apresentar como outro.
        if str(document.get("issuer", "")).rstrip("/") != issuer:
            raise SSOFailure("o documento de descoberta declara outro issuer",
                             key="sso.test_document_other_issuer")
        for field_name in ("authorization_endpoint", "token_endpoint", "userinfo_endpoint"):
            target = str(document.get(field_name) or "")
            if not target:
                raise SSOFailure(f"o documento de descoberta não traz {field_name}",
                                 key="sso.test_endpoint_missing", endpoint=field_name)
            # O endereço é recusado AQUI, e não só na hora de usá-lo: um
            # documento que aponta o token_endpoint para `http://` não vale nada
            # inteiro, e guardá-lo seria repetir a recusa a cada passo.
            if not _secure_transport(target):
                raise SSOFailure(f"{field_name} do documento de descoberta está sem TLS",
                                 key="sso.test_endpoint_insecure", endpoint=field_name)
    except Exception as error:
        _log.warning("SSO: a descoberta do emissor falhou (%s)", error)
        with _lock:
            _discoveries[issuer] = (now + DISCOVERY_FAILURE_TTL, None)
        if isinstance(error, SSOFailure):
            raise
        raise SSOFailure(f"descoberta falhou: {type(error).__name__}",
                         key="sso.test_discovery_error", kind=type(error).__name__) from error

    with _lock:
        _discoveries[issuer] = (now + DISCOVERY_TTL, document)
    return document


def forget_discoveries() -> None:
    """Zera o cache. Existe para a suíte, e para um reload futuro."""
    with _lock:
        _discoveries.clear()


# ---------------------------------------------------------------------------
# OIDC
# ---------------------------------------------------------------------------

def new_flow_secret() -> str:
    return secrets.token_urlsafe(32)


def new_verifier() -> str:
    return secrets.token_urlsafe(64)


def challenge_for(verifier: str) -> str:
    """PKCE S256, base64url sem preenchimento.

    **Sempre** S256, nunca "plain": o painel roda em HTTP no loopback, o `code`
    passa pela barra de endereços e fica no histórico. State e nonce sozinhos
    não protegem contra um code interceptado, e a decisão não muda com o
    ambiente -- atrás de um túnel HTTPS o risco cai, mas o custo de S256 é zero.
    """
    digest = hashlib.sha256((verifier or "").encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def authorization_params(config: SSOConfig, state: str, nonce: str,
                              challenge: str) -> Dict[str, str]:
    """Os campos da ida, separados de como eles viram endereço.

    Quem já calculou o desafio PKCE monta a URL com estes campos sem refazer a
    conta, e a lista de campos continua existindo num lugar só.
    """
    return {
        "response_type": "code",
        "client_id": config.client_id,
        "redirect_uri": config.callback_url(),
        "scope": config.scopes or DEFAULT_SCOPES,
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        # Escolher a conta explicitamente: sem isto, quem já está logado no
        # provedor com OUTRA conta entra com ela sem ver qual é.
        "prompt": "select_account",
    }


def authorization_url(document: dict, config: SSOConfig,
                       state: str, nonce: str, verifier: str) -> str:
    """Endereço para onde o navegador é enviado, já com PKCE."""
    target = str(document.get("authorization_endpoint") or "")
    separator = "&" if "?" in target else "?"
    return target + separator + urllib.parse.urlencode(
        authorization_params(config, state, nonce, challenge_for(verifier))
    )


def exchange_code(document: dict, config: SSOConfig, secret: str,
                 code: str, verifier: str) -> dict:
    """Troca o `code` pelos tokens, autenticando o cliente por client_secret_basic."""
    body = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "code": code,
        # O MESMO endereço enviado na ida, e sempre o da configuração.
        "redirect_uri": config.callback_url(),
        "code_verifier": verifier,
    }).encode("utf-8")
    credential = "{}:{}".format(
        urllib.parse.quote(config.client_id, safe=""),
        urllib.parse.quote(secret, safe=""),
    )
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
        "Authorization": "Basic " + base64.b64encode(credential.encode("utf-8")).decode("ascii"),
    }
    response = _http_request(str(document.get("token_endpoint") or ""), body, headers)
    if response.get("error"):
        raise SSOFailure("o provedor recusou a troca do code")
    if not response.get("id_token") or not response.get("access_token"):
        raise SSOFailure("a troca do code não devolveu os dois tokens")
    return response


def decode_payload(id_token: str) -> dict:
    """Lê o corpo do `id_token` sem verificar a assinatura -- ver o topo do módulo."""
    parts = (id_token or "").split(".")
    if len(parts) != 3:
        raise SSOFailure("id_token malformado")
    body = parts[1]
    # base64url do JWT vem sem preenchimento; sem isto a decodificação levanta.
    body += "=" * (-len(body) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(body.encode("ascii")).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, TypeError) as error:
        raise SSOFailure("id_token com corpo ilegível") from error


def same_text(a: str, b: str) -> bool:
    """Comparação em tempo constante que aceita qualquer texto.

    `hmac.compare_digest` levanta TypeError com `str` fora de ASCII, e o `state`
    da query é escolhido por quem chama -- comparar os bytes evita transformar
    um valor hostil em erro 500.
    """
    return hmac.compare_digest(str(a or "").encode("utf-8"), str(b or "").encode("utf-8"))


def verify_id_token(payload: dict, config: SSOConfig, nonce: str,
                     now: Optional[float] = None) -> None:
    """Lista fechada de conferências. Levanta FalhaDeSSO na primeira que falhar."""
    now = now if now is not None else time.time()

    if str(payload.get("iss", "")).rstrip("/") != config.issuer:
        raise SSOFailure("iss do id_token difere do issuer configurado")

    audience = payload.get("aud")
    audiences = audience if isinstance(audience, list) else [audience]
    if config.client_id not in [str(item) for item in audiences if item is not None]:
        raise SSOFailure("aud do id_token não contém o client_id")
    if len(audiences) > 1 and str(payload.get("azp", "")) != config.client_id:
        raise SSOFailure("id_token com várias audiências e azp que não é nosso")

    try:
        expires = float(payload.get("exp"))
        issued_at = float(payload.get("iat"))
    except (TypeError, ValueError) as error:
        raise SSOFailure("id_token sem exp/iat utilizáveis") from error
    if expires <= now:
        raise SSOFailure("id_token expirado")
    if abs(now - issued_at) > CLOCK_SKEW:
        raise SSOFailure("iat fora da tolerância: confira o relógio do container")

    if not same_text(str(payload.get("nonce", "")), nonce):
        raise SSOFailure("nonce do id_token difere do que saiu daqui")


_consumed_states: Dict[str, float] = {}


def state_already_used(state: str, now: Optional[float] = None) -> bool:
    """Uso único do estado da ida. Devolve True se ele JÁ tinha sido gasto.

    Apagar o cookie na volta não basta: quem guardou o valor pode reapresentá-lo.
    O `code` também morre na primeira troca -- mas isso depende do provedor, e o
    controle de quem entra neste painel tem de ser nosso.
    """
    now = now if now is not None else time.time()
    with _lock:
        _purge_expired(now)
        if state in _consumed_states:
            return True
        _consumed_states[state] = now
        return False


def fetch_userinfo(document: dict, access_token: str) -> dict:
    """Ancora o `sub`: o userinfo só responde a quem tem o access_token."""
    return _http_request(
        str(document.get("userinfo_endpoint") or ""),
        headers={"Authorization": "Bearer " + str(access_token or ""),
                    "Accept": "application/json"},
    )


def _sub_identifies(value: object) -> bool:
    """Um `sub` que aponta alguém: texto com algo dentro, ou número.

    `false`, uma lista vazia ou só espaços passavam por "presente" e conferiam
    com o mesmo valor do outro lado, tanto quanto o vazio que já era recusado.
    """
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    return isinstance(value, str) and bool(value.strip())


def email_from_userinfo(userinfo: dict, payload: dict) -> str:
    """Confere o vínculo e devolve o e-mail verificado, ou levanta."""
    # OIDC Core 5.3.2: o `sub` do userinfo TEM de ser o mesmo do id_token.
    # Ausente nos dois, "igual" não amarra nada: vazio conferia com vazio.
    token_sub = payload.get("sub")
    userinfo_sub = userinfo.get("sub")
    if not _sub_identifies(token_sub) or not _sub_identifies(userinfo_sub):
        raise SSOFailure("o provedor não devolveu sub no id_token e no userinfo")
    if not same_text(str(userinfo_sub), str(token_sub)):
        raise SSOFailure("sub do userinfo difere do sub do id_token")
    verified = userinfo.get("email_verified")
    if verified is None:
        verified = payload.get("email_verified")
    # Sem esta conferência, qualquer conta com e-mail não confirmado no provedor
    # passaria pela allowlist de domínio.
    if verified is not True and str(verified).lower() != "true":
        raise SSOFailure("o provedor não afirma que o e-mail foi verificado")
    email = str(userinfo.get("email") or payload.get("email") or "").strip().lower()
    if not email:
        raise SSOFailure("o provedor não devolveu e-mail")
    return email


# ---------------------------------------------------------------------------
# SAML2 -- o que é NOSSO
# ---------------------------------------------------------------------------
#
# A validação da assinatura XML é da biblioteca (`python3-saml`), importada de
# forma preguiçosa. O que não é dela, e por isso está aqui: o conjunto de
# requisições pendentes (que é o que dá sentido ao `InResponseTo`) e o cache de
# repetição do ID da asserção -- a biblioteca NÃO guarda IDs já consumidos.

_saml_available: Optional[bool] = None


def saml_available() -> bool:
    """A biblioteca de SAML está instalada nesta imagem?

    Import preguiçoso e resultado guardado: quem só quer OIDC não carrega nada,
    e a aba SAML da tela aparece desabilitada com a mensagem traduzida em vez de
    o painel quebrar.
    """
    global _saml_available
    if _saml_available is None:
        try:
            import onelogin.saml2.auth  # noqa: F401
            _saml_available = True
        except Exception:
            _saml_available = False
    return _saml_available


def _purge_expired(now: float) -> None:
    """Descarta o que saiu da janela, para a memória não crescer sem limite."""
    for stored in (_pending, _consumed_assertions, _consumed_states):
        for identifier in list(stored):
            if now - stored[identifier] > PENDING_TTL:
                stored.pop(identifier, None)


def new_request_id() -> str:
    """ID de AuthnRequest. Começa com "_" porque xs:ID não aceita dígito inicial."""
    return "_" + secrets.token_hex(16)


def register_pending(identifier: str, now: Optional[float] = None) -> None:
    """Anota uma AuthnRequest à espera de resposta, com teto duro de memória."""
    now = now if now is not None else time.time()
    with _lock:
        _purge_expired(now)
        if len(_pending) >= PENDING_LIMIT:
            # Descarta o mais antigo: a rota é pública, e sem teto ela vira
            # consumo de memória ilimitado.
            oldest = min(_pending, key=_pending.get)
            _pending.pop(oldest, None)
        _pending[identifier] = now


def consume_pending(identifier: str, now: Optional[float] = None) -> bool:
    """Uso único: a mesma resposta não vale duas vezes."""
    now = now if now is not None else time.time()
    if not identifier:
        return False
    with _lock:
        _purge_expired(now)
        return _pending.pop(identifier, None) is not None


def assertion_already_used(identifier: str, now: Optional[float] = None) -> bool:
    """Cache de repetição: dentro da janela de validade, um ID vale uma vez só."""
    now = now if now is not None else time.time()
    with _lock:
        _purge_expired(now)
        if identifier in _consumed_assertions:
            return True
        _consumed_assertions[identifier] = now
        return False


def forget_flow_state() -> None:
    """Zera pendentes, repetições e estados gastos. Existe para a suíte."""
    with _lock:
        _pending.clear()
        _consumed_assertions.clear()
        _consumed_states.clear()


# InResponseTo do elemento raiz. Serve APENAS para achar qual AuthnRequest nossa
# está sendo respondida; quem confere o valor de verdade é a biblioteca, contra
# o `request_id` que passamos, e sobre conteúdo assinado.
_RX_IN_RESPONSE_TO = re.compile(r'InResponseTo="([^"]+)"')


def in_response_to(saml_response: str) -> str:
    """Lê o InResponseTo da resposta. Resposta sem ele é RECUSADA.

    Uma resposta sem `InResponseTo` é o fluxo iniciado pelo IdP, e esse é o
    vetor clássico de CSRF de login em SAML: o atacante entrega ao navegador da
    vítima uma asserção legítima da conta DELE.
    """
    try:
        raw_bytes = base64.b64decode(saml_response or "", validate=False)
    except Exception as error:
        raise SSOFailure("SAMLResponse não é base64") from error
    match = _RX_IN_RESPONSE_TO.search(raw_bytes.decode("utf-8", "replace"))
    if not match:
        raise SSOFailure("resposta sem InResponseTo (iniciada pelo IdP) é recusada")
    return match.group(1)


def _attribute(value: str) -> str:
    """Escapa um valor para caber num atributo XML."""
    return (
        str(value or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def build_authn_request(config: Any, identifier: str,
                        now: Optional[float] = None) -> str:
    """AuthnRequest mínima, NÃO assinada.

    Assinar exigiria uma chave privada do SP -- mais um segredo, mais um arquivo
    0600 -- e quase nenhum IdP a exige. Se o do cliente exigir, é a próxima
    versão, com a chave seguindo a mesma regra do segredo OIDC.
    """
    if isinstance(config, dict):
        config = _config_from(config)
    now = now if now is not None else time.time()
    instant = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return (
        '<samlp:AuthnRequest xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol"'
        ' xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"'
        f' ID="{_attribute(identifier)}" Version="2.0"'
        f' IssueInstant="{instant}"'
        f' Destination="{_attribute(config.idp_sso_url)}"'
        f' AssertionConsumerServiceURL="{_attribute(config.acs_url())}"'
        ' ProtocolBinding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST">'
        f'<saml:Issuer>{_attribute(config.entity_id())}</saml:Issuer>'
        '</samlp:AuthnRequest>'
    )


def saml_redirect_url(config: Any, xml: str) -> str:
    """HTTP-Redirect binding: deflate cru, base64 e querystring.

    Não é HTTP-POST binding porque um `<form action="https://idp/...">` bateria
    na CSP do painel, que declara `form-action 'self'` -- o navegador bloqueia a
    submissão e nada na tela explica por quê.
    """
    if isinstance(config, dict):
        config = _config_from(config)
    compressor = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
    raw_bytes = compressor.compress(xml.encode("utf-8")) + compressor.flush()
    param = base64.b64encode(raw_bytes).decode("ascii")
    separator = "&" if "?" in config.idp_sso_url else "?"
    return config.idp_sso_url + separator + urllib.parse.urlencode({"SAMLRequest": param})


def library_settings(config: Any) -> dict:
    """Settings do `python3-saml`, com os defaults perigosos sobrescritos.

    Por padrão a biblioteca monta a URL do ACS a partir de `http_host`/`https`
    da requisição e compara o `Destination` com ela -- exatamente a porta que
    fechamos no OIDC. Aqui tudo sai de `sso.base_url`.
    """
    if isinstance(config, dict):
        config = _config_from(config)
    return {
        "strict": True,
        "debug": False,
        "sp": {
            "entityId": config.entity_id(),
            "assertionConsumerService": {
                "url": config.acs_url(),
                "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST",
            },
            "NameIDFormat": "urn:oasis:names:tc:SAML:2.0:nameid-format:emailAddress",
        },
        "idp": {
            "entityId": config.idp_entity_id,
            "singleSignOnService": {
                "url": config.idp_sso_url,
                "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect",
            },
            "x509cert": config.idp_cert,
        },
        "security": {
            "wantAssertionsSigned": True,
            "wantMessagesSigned": True,
            "rejectUnsolicitedResponsesWithInResponseTo": True,
            "wantNameId": True,
            # O painel identifica pelo NameID no formato de e-mail, e muitos
            # provedores mandam só isso. O default da biblioteca é exigir um
            # bloco de atributos, o que recusaria asserções perfeitamente
            # válidas -- e a tentação seguinte seria relaxar algo que importa.
            "wantAttributeStatement": False,
            "authnRequestsSigned": False,
            "wantAssertionsEncrypted": False,
            "requestedAuthnContext": False,
        },
    }


def request_data(config: Any, post: Dict[str, str]) -> dict:
    """O dicionário que a biblioteca lê no lugar da requisição.

    Montado por NÓS a partir de `sso.base_url`: nenhum cabeçalho da requisição
    entra aqui, que é o que impede o cliente de escolher o `Destination` aceito.
    """
    if isinstance(config, dict):
        config = _config_from(config)
    parts = urllib.parse.urlsplit(config.base_url)
    # A porta viaja DENTRO do `http_host`, e não num campo próprio. O campo
    # separado está obsoleto na biblioteca, e preenchê-lo com vazio -- o que
    # acontece quando a `base_url` não declara porta -- fazia a biblioteca
    # montar "https://painel.exemplo.com:/sso/saml/acs", com dois-pontos e sem
    # número, e recusar a própria asserção correta dizendo que o destino não
    # batia. Encontrado na bancada, com asserção assinada de verdade.
    return {
        "https": "on" if parts.scheme == "https" else "off",
        "http_host": parts.netloc,
        "script_name": urllib.parse.urlsplit(config.acs_url()).path,
        "get_data": {},
        "post_data": dict(post or {}),
    }


def process_saml_response(config: Any, saml_response: str,
                           pending_id: str, now: Optional[float] = None) -> str:
    """Valida a resposta do IdP e devolve o e-mail. Levanta FalhaDeSSO se algo falhar.

    A assinatura, o `Audience`, as janelas de tempo, o `Destination` e o
    `InResponseTo` são conferidos pela biblioteca -- é para isso que ela existe,
    e é por isso que ela é dependência: defender-se de XML Signature Wrapping
    exige amarrar a referência da assinatura ao elemento efetivamente lido, o
    que não se faz com regex nem com `xml.etree`.
    """
    if isinstance(config, dict):
        config = _config_from(config)
    if not saml_available():
        raise SSOFailure("SAML2 não está disponível nesta imagem")
    from onelogin.saml2.auth import OneLogin_Saml2_Auth  # import preguiçoso

    try:
        saml_auth = OneLogin_Saml2_Auth(
            request_data(config, {"SAMLResponse": saml_response}),
            library_settings(config),
        )
        # `request_id` é o que liga o NOSSO conjunto de pendentes à validação da
        # biblioteca: sem ele, `InResponseTo` não é conferido contra nada.
        saml_auth.process_response(request_id=pending_id)
    except Exception as error:
        # Malformed XML, a DTD or an encrypted assertion raise instead of being
        # reported through `get_errors`. Only the type: the text quotes the response.
        raise SSOFailure(
            f"could not process the SAML response ({type(error).__name__})"
        ) from None
    errors = saml_auth.get_errors()
    if errors or not saml_auth.is_authenticated():
        # O motivo detalhado da biblioteca vai junto: ele nomeia QUAL condição
        # falhou (prazo, audiência, destino, assinatura) e é o que torna o log
        # interno útil. Não carrega credencial -- a asserção em si nunca entra.
        raise SSOFailure(
            "a biblioteca recusou a asserção: "
            + ", ".join(errors)
            + " (" + str(saml_auth.get_last_error_reason() or "sem detalhe") + ")"
        )

    # Repetição dentro da janela de validade: a biblioteca NÃO guarda IDs já
    # consumidos, então este controle é nosso.
    identifier = saml_auth.get_last_assertion_id()
    if identifier and assertion_already_used(identifier, now):
        raise SSOFailure("asserção repetida dentro da janela de validade")

    email = str(saml_auth.get_nameid() or "").strip().lower()
    if "@" not in email:
        attributes = saml_auth.get_attributes() or {}
        for name in ("email", "mail", "urn:oid:0.9.2342.19200300.100.1.3",
                     "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress"):
            values = attributes.get(name) or []
            if values:
                email = str(values[0]).strip().lower()
                break
    if "@" not in email:
        raise SSOFailure("a asserção não traz e-mail")
    return email


def sp_metadata(config: Any) -> str:
    """XML de metadados que o operador entrega ao IdP.

    Servido apenas COM sessão: não há pressa nenhuma em publicá-lo sem login, e
    cada rota pública a mais é superfície a mais.
    """
    if isinstance(config, dict):
        config = _config_from(config)
    if not saml_available():
        raise SSOFailure("SAML2 não está disponível nesta imagem")
    from onelogin.saml2.settings import OneLogin_Saml2_Settings  # import preguiçoso

    saml_settings = OneLogin_Saml2_Settings(library_settings(config), sp_validation_only=True)
    metadata = saml_settings.get_sp_metadata()
    # A biblioteca devolve `bytes` quando o SP tem certificado e `str` quando
    # não tem -- e o nosso não tem, porque a AuthnRequest não é assinada nesta
    # versão. Tratar os dois casos evita um AttributeError subindo até o
    # handler, onde nada o capturaria.
    if isinstance(metadata, bytes):
        return metadata.decode("utf-8")
    return str(metadata)


# ---------------------------------------------------------------------------
# Testes de Conexão (OIDC e SAML2)
# ---------------------------------------------------------------------------

def check_oidc_connection(issuer: str, client_id: str = "", client_secret: str = "",
                        base_url: str = "", lang: str = DEFAULT_LANGUAGE) -> Tuple[bool, str]:
    """Testa a conexão com o provedor OIDC consultando o documento de descoberta."""
    issuer = (issuer or "").strip().rstrip("/")
    if not issuer:
        return False, translate("sso.test_issuer_missing", lang)
    parts = urllib.parse.urlsplit(issuer)
    if parts.query or parts.fragment or not parts.netloc:
        return False, translate("sso.test_issuer_invalid", lang)
    if not _secure_transport(issuer):
        return False, translate("sso.test_issuer_insecure", lang)
    clear_discovery_cache()
    try:
        doc = discover(issuer)
    except Exception as e:
        key = getattr(e, "key", "")
        detail = translate(key, lang, **e.params) if key else str(e)
        return False, translate("sso.test_discovery_failed", lang, detail=detail)

    if str(doc.get("issuer", "")).rstrip("/") != issuer:
        return False, translate("sso.test_issuer_mismatch", lang,
                                found=doc.get("issuer"), expected=issuer)

    for endpoint in ("authorization_endpoint", "token_endpoint", "userinfo_endpoint"):
        val = str(doc.get(endpoint) or "")
        if not val:
            return False, translate("sso.test_endpoint_missing", lang, endpoint=endpoint)
        if not _secure_transport(val):
            return False, translate("sso.test_endpoint_insecure", lang, endpoint=endpoint)

    return True, translate("sso.test_oidc_ok", lang)


def check_saml_connection(idp_entity_id: str, idp_sso_url: str, idp_cert: str,
                        base_url: str = "", lang: str = DEFAULT_LANGUAGE) -> Tuple[bool, str]:
    """Testa a configuração do IdP SAML2 e a geração de metadados do SP."""
    idp_entity_id = (idp_entity_id or "").strip()
    idp_sso_url = (idp_sso_url or "").strip()
    idp_cert = (idp_cert or "").strip()

    if not idp_entity_id:
        return False, translate("sso.test_entity_id_missing", lang)
    if not idp_sso_url:
        return False, translate("sso.test_sso_url_missing", lang)
    if not _secure_transport(idp_sso_url):
        return False, translate("sso.test_sso_url_insecure", lang)
    if not idp_cert:
        return False, translate("sso.test_cert_missing", lang)

    clean_cert = idp_cert.replace("-----BEGIN CERTIFICATE-----", "").replace("-----END CERTIFICATE-----", "").strip()
    clean_cert = "".join(clean_cert.split())
    if len(clean_cert) < 64:
        return False, translate("sso.test_cert_short", lang)

    try:
        base64.b64decode(clean_cert, validate=True)
    except Exception:
        return False, translate("sso.test_cert_not_base64", lang)

    if not saml_available():
        return False, translate("sso.test_saml_library_missing", lang)

    try:
        base = (base_url or "https://localhost").rstrip("/")
        check_config = SSOConfig(
            provider="saml",
            saml_enabled=True,
            base_url=base,
            idp_entity_id=idp_entity_id,
            idp_sso_url=idp_sso_url,
            idp_cert=clean_cert,
            domains=("exemplo.com",),
        )
        xml_sp = sp_metadata(check_config)
        if not xml_sp or ("<md:EntityDescriptor" not in xml_sp and "<EntityDescriptor" not in xml_sp):
            return False, translate("sso.test_metadata_failed", lang)
    except Exception as e:
        return False, translate("sso.test_saml_failed", lang, detail=str(e))

    return True, translate("sso.test_saml_ok", lang)


# ---------------------------------------------------------------------------
# Ligação com as rotas deste painel
# ---------------------------------------------------------------------------

_write_secret_file = write_secret

PROVIDERS = ("", "oidc", "saml", "both", "all")
ROUTE_CALLBACK = ROUTE_OIDC_CALLBACK


def secret_path(base_dir: str) -> str:
    """O arquivo do segredo, ao lado da credencial de recuperação."""
    return os.path.join(base_dir or ".", SECRET_FILE)


def secret_is_from_env() -> bool:
    """A tela trava o campo quando o ambiente manda, como já faz com a senha."""
    return bool(secret_from_environment())


def read_secret(path_or_dir: str):
    """O segredo em vigor, ou vazio. Aceita arquivo ou diretório."""
    if not path_or_dir:
        return ("", False) if path_or_dir is not None else ""
    if os.path.isdir(path_or_dir) or not os.path.basename(path_or_dir).endswith(SECRET_FILE):
        path = secret_path(path_or_dir) if os.path.isdir(path_or_dir) else path_or_dir
        return _read_secret_value(path)[0]
    return _read_secret_value(path_or_dir)


def write_secret(path_or_dir: str, value: str) -> bool:
    """Grava o segredo 0600 no diretório ou arquivo dado. False quando o disco recusa."""
    if not path_or_dir:
        return False
    if os.path.isdir(path_or_dir) or not os.path.basename(path_or_dir).endswith(SECRET_FILE):
        path = secret_path(path_or_dir)
    else:
        path = path_or_dir
    return _write_secret_file(path, str(value or "").strip())


def normalize_base_url(url: str) -> str:
    return str(url or "").strip().rstrip("/")


def safe_url(url: str) -> bool:
    """Aceita `https` em qualquer lugar e `http` apenas no loopback."""
    return _secure_transport(url)


def valid_base_url(url: str) -> bool:
    """Origem pública EXATA: esquema e host, sem caminho, sem consulta."""
    if not url:
        return False
    parts = urllib.parse.urlsplit(str(url).strip())
    if parts.scheme not in ("http", "https"):
        return False
    if not parts.netloc:
        return False
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        return False
    return safe_url(url)


def redirect_uri(config: Dict[str, object]) -> str:
    """SEMPRE da configuração, JAMAIS do cabeçalho `Host`."""
    return str(config.get("base_url") or "").rstrip("/") + ROUTE_OIDC_CALLBACK


def provider_name(config: Optional[Dict[str, object]]) -> str:
    """Como o botão da tela de login chama o provedor."""
    if not config:
        return ""
    if config.get("oidc_issuer") or config.get("issuer"):
        origin = str(config.get("issuer") or config.get("oidc_issuer") or "")
        return urllib.parse.urlsplit(origin).hostname or origin
    if config.get("idp_sso_url") or config.get("idp_entity_id"):
        origin = str(config.get("idp_sso_url") or config.get("idp_entity_id") or "")
        return urllib.parse.urlsplit(origin).hostname or origin
    return ""


def read_config(prefs_path: str) -> Dict[str, str]:
    """Tudo o que a tela precisa mostrar. NUNCA inclui o segredo do cliente."""
    from .prefs import get_preference

    def read(key: str, default: str = "") -> str:
        return (get_preference(prefs_path, key, default) or "").strip()

    prov = read(KEY_PROVIDER).lower()
    password_on = "1" if read(KEY_PASSWORD_ENABLED, "1") != "0" else "0"
    oidc_on = "1" if read(KEY_OIDC_ENABLED, "1" if prov in ("oidc", "both", "all") else "0") == "1" else "0"
    saml_on = "1" if read(KEY_SAML_ENABLED, "1" if prov in ("saml", "both", "all") else "0") == "1" else "0"

    base_url = read(KEY_BASE_URL).rstrip("/")
    issuer = read(KEY_OIDC_ISSUER).rstrip("/")
    client_id = read(KEY_OIDC_CLIENT_ID)
    scopes = read(KEY_OIDC_SCOPES) or DEFAULT_SCOPES
    idp_entity = read(KEY_SAML_IDP_ENTITY_ID)
    idp_sso = read(KEY_SAML_IDP_SSO_URL)
    idp_cert = read(KEY_SAML_IDP_CERT)

    return {
        "enabled": prov,
        "password_enabled": password_on,
        "oidc_enabled": oidc_on,
        "saml_enabled": saml_on,
        "base_url": base_url,
        "issuer": issuer,
        "oidc_issuer": issuer,
        "client_id": client_id,
        "oidc_client_id": client_id,
        "scopes": scopes,
        "oidc_scopes": scopes,
        "idp_entity_id": idp_entity,
        "saml_idp_entity_id": idp_entity,
        "idp_sso_url": idp_sso,
        "saml_idp_sso_url": idp_sso,
        "idp_cert": idp_cert,
        "saml_idp_cert": idp_cert,
        "allowed_domains": read(KEY_ALLOWED_DOMAINS),
        "allowed_emails": read(KEY_ALLOWED_EMAILS),
        "updated_at": read(KEY_UPDATED_AT),
    }


def save_config(prefs_path: str, fields: Dict[str, str]) -> bool:
    """Grava a configuração não sensível. O segredo tem caminho próprio."""
    password_on = "1" if str(fields.get("password_enabled", "1")).strip() in ("1", "true", "on", "yes") else "0"

    prov_in = str(fields.get("enabled", "")).strip().lower()
    if "oidc_enabled" in fields:
        oidc_on = "1" if str(fields.get("oidc_enabled", "")).strip() in ("1", "true", "on", "yes") else "0"
    else:
        oidc_on = "1" if prov_in in ("oidc", "both", "all") else "0"

    if "saml_enabled" in fields:
        saml_on = "1" if str(fields.get("saml_enabled", "")).strip() in ("1", "true", "on", "yes") else "0"
    else:
        saml_on = "1" if prov_in in ("saml", "both", "all") else "0"

    if prov_in == "":
        if "oidc_enabled" not in fields and "saml_enabled" not in fields:
            oidc_on = "0"
            saml_on = "0"

    if oidc_on == "1" and saml_on == "1":
        prov = "both"
    elif oidc_on == "1":
        prov = "oidc"
    elif saml_on == "1":
        prov = "saml"
    else:
        prov = ""

    idp_entity = (fields.get("idp_entity_id") or fields.get("saml_idp_entity_id") or "").strip()
    idp_sso = (fields.get("idp_sso_url") or fields.get("saml_idp_sso_url") or "").strip()
    idp_cert = (fields.get("idp_cert") or fields.get("saml_idp_cert") or "").strip()

    return save(prefs_path, {
        KEY_PROVIDER: prov,
        KEY_PASSWORD_ENABLED: password_on,
        KEY_OIDC_ENABLED: oidc_on,
        KEY_SAML_ENABLED: saml_on,
        KEY_BASE_URL: normalize_base_url(fields.get("base_url", "")),
        KEY_OIDC_ISSUER: normalize_base_url(fields.get("issuer", "") or fields.get("oidc_issuer", "")),
        KEY_OIDC_CLIENT_ID: (fields.get("client_id") or fields.get("oidc_client_id") or "").strip(),
        KEY_OIDC_SCOPES: (fields.get("scopes") or fields.get("oidc_scopes") or "").strip() or DEFAULT_SCOPES,
        KEY_SAML_IDP_ENTITY_ID: idp_entity,
        KEY_SAML_IDP_SSO_URL: idp_sso,
        KEY_SAML_IDP_CERT: idp_cert,
        KEY_ALLOWED_DOMAINS: fields.get("allowed_domains", ""),
        KEY_ALLOWED_EMAILS: fields.get("allowed_emails", ""),
    })


def config_problems(fields: Dict[str, str], has_secret: bool) -> Tuple[str, ...]:
    """Chaves de tradução do que impede LIGAR o SSO OIDC."""
    problems = []
    if not valid_base_url(fields.get("base_url", "")):
        problems.append("sso.need_base_url")
    if not str(fields.get("issuer", "")).strip() or not safe_url(fields.get("issuer", "")):
        problems.append("sso.need_issuer")
    if not str(fields.get("client_id", "")).strip():
        problems.append("sso.need_client_id")
    if not has_secret:
        problems.append("sso.need_secret")
    if not split_list(fields.get("allowed_domains", "")) and not split_list(
        fields.get("allowed_emails", "")
    ):
        problems.append("sso.need_allowlist")
    return tuple(problems)


def saml_problems(fields: Dict[str, str]) -> Tuple[str, ...]:
    """Chaves de tradução do que impede LIGAR o SSO SAML2."""
    problems = []
    if not valid_base_url(fields.get("base_url", "")):
        problems.append("sso.need_base_url")
    if not str(fields.get("idp_entity_id", "")).strip():
        problems.append("sso.save_refused_fields")
    if not str(fields.get("idp_sso_url", "")).strip() or not safe_url(fields.get("idp_sso_url", "")):
        problems.append("sso.save_refused_fields")
    if not str(fields.get("idp_cert", "")).strip():
        problems.append("sso.save_refused_fields")
    if not saml_available():
        problems.append("sso.save_refused_saml")
    if not split_list(fields.get("allowed_domains", "")) and not split_list(
        fields.get("allowed_emails", "")
    ):
        problems.append("sso.need_allowlist")
    return tuple(problems)


def effective_config(prefs_path: str, base_dir: str) -> Optional[Dict[str, object]]:
    """A configuração que o fluxo usa, ou None quando o SSO não deve funcionar."""
    if disabled_by_environment():
        return None

    fields = read_config(prefs_path)
    prov = fields.get("enabled", "")
    oidc_active = fields.get("oidc_enabled") == "1" or prov in ("oidc", "both", "all")
    saml_active = fields.get("saml_enabled") == "1" or prov in ("saml", "both", "all")

    if not oidc_active and not saml_active:
        return None

    secret = read_secret(base_dir) if base_dir else ""
    oidc_valid = bool(oidc_active and not config_problems(fields, bool(secret)))
    saml_valid = bool(saml_active and not saml_problems(fields))

    if not oidc_valid and not saml_valid:
        return None

    return {
        "enabled": prov,
        "password_enabled": fields.get("password_enabled") != "0",
        "oidc_enabled": oidc_valid,
        "saml_enabled": saml_valid,
        "base_url": normalize_base_url(fields.get("base_url", "")),
        "issuer": normalize_base_url(fields.get("issuer", "")),
        "oidc_issuer": normalize_base_url(fields.get("issuer", "")),
        "client_id": fields.get("client_id", ""),
        "client_secret": secret,
        "scopes": fields.get("scopes", "") or DEFAULT_SCOPES,
        "idp_entity_id": fields.get("idp_entity_id", ""),
        "idp_sso_url": fields.get("idp_sso_url", ""),
        "idp_cert": fields.get("idp_cert", ""),
        "allowed_domains": fields.get("allowed_domains", ""),
        "allowed_emails": fields.get("allowed_emails", ""),
    }


def _to_bool(val: Any, default: bool = False) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s in ("1", "true", "on", "yes"):
        return True
    if s in ("0", "false", "off", "no", ""):
        return False
    return default


def _config_from(config: Dict[str, object]) -> SSOConfig:
    """O dicionário que as rotas carregam, no formato do núcleo."""
    def field_name(*names: str) -> str:
        for name in names:
            value = str(config.get(name) or "").strip()
            if value:
                return value
        return ""

    prov = str(config.get("enabled", "")).strip().lower()

    if "oidc_enabled" in config:
        oidc_on = _to_bool(config.get("oidc_enabled"))
    else:
        oidc_on = prov in ("oidc", "both", "all")

    if "saml_enabled" in config:
        saml_on = _to_bool(config.get("saml_enabled"))
    else:
        saml_on = prov in ("saml", "both", "all")

    if "password_enabled" in config:
        password_on = _to_bool(config.get("password_enabled"), default=True)
    else:
        password_on = True

    if prov == "" and "oidc_enabled" not in config and "saml_enabled" not in config:
        oidc_on = False
        saml_on = False

    return SSOConfig(
        provider=prov,
        oidc_enabled=oidc_on,
        saml_enabled=saml_on,
        password_enabled=password_on,
        base_url=field_name("base_url").rstrip("/"),
        issuer=field_name("issuer", "oidc_issuer").rstrip("/"),
        client_id=field_name("client_id", "oidc_client_id"),
        scopes=field_name("scopes", "oidc_scopes") or DEFAULT_SCOPES,
        idp_entity_id=field_name("idp_entity_id", "saml_idp_entity_id"),
        idp_sso_url=field_name("idp_sso_url", "saml_idp_sso_url"),
        idp_cert=field_name("idp_cert", "saml_idp_cert"),
        domains=split_list(field_name("allowed_domains")),
        emails=split_list(field_name("allowed_emails")),
        has_secret=bool(config.get("client_secret")),
    )


def clear_discovery_cache() -> None:
    """Zera o documento memorizado. O emissor pode ter mudado na tela."""
    forget_discoveries()


def try_discover(issuer: str, now: Optional[float] = None) -> Optional[Dict[str, object]]:
    """O documento do emissor, ou None quando ele não responde. Levanta ErroDeSSO se o emissor for inseguro."""
    if not _secure_transport(issuer):
        raise SSOFailure("o emissor precisa de HTTPS fora do loopback")
    try:
        return discover(issuer, now=now)
    except SSOFailure:
        return None


def authorization_url(
    arg1: Any,
    arg2: Any,
    state: str,
    nonce: str,
    challenge_or_verifier: str,
) -> str:
    """Para onde mandamos o navegador. O `redirect_uri` sai da configuração."""
    if isinstance(arg1, dict) and "authorization_endpoint" in arg1:
        doc = arg1
        cfg = _config_from(arg2) if isinstance(arg2, dict) else arg2
        challenge = challenge_for(challenge_or_verifier)
    elif isinstance(arg2, dict) and "authorization_endpoint" in arg2:
        doc = arg2
        cfg = _config_from(arg1) if isinstance(arg1, dict) else arg1
        challenge = challenge_or_verifier
    elif isinstance(arg1, SSOConfig):
        cfg = arg1
        doc = arg2
        challenge = challenge_or_verifier
    else:
        cfg = _config_from(arg2) if isinstance(arg2, dict) else arg2
        doc = arg1
        challenge = challenge_or_verifier

    target = str(doc.get("authorization_endpoint") if isinstance(doc, dict) else getattr(doc, "authorization_endpoint", "") or "")
    separator = "&" if "?" in target else "?"
    return target + separator + urllib.parse.urlencode(
        authorization_params(cfg, state, nonce, challenge)
    )


def finish_login(*, config: Dict[str, object], state: Optional[Dict[str, str]],
                  params: Dict[str, str],
                  now: Optional[float] = None) -> Tuple[str, str]:
    """Valida a volta do provedor. Devolve (email, motivo_da_recusa)."""
    target = _config_from(config)
    try:
        if not state or not state.get("state"):
            raise SSOFailure("cookie de estado ausente ou corrompido")
        if not same_text(str(params.get("state") or ""), str(state["state"])):
            raise SSOFailure("state diferente do gravado no cookie")
        if state_already_used(str(state["state"]), now):
            raise SSOFailure("state já gasto: volta repetida")
        if params.get("error"):
            raise SSOFailure("o provedor devolveu erro na autorização")
        code = str(params.get("code") or "").strip()
        if not code:
            raise SSOFailure("code ausente na volta do provedor")

        document = discover(target.issuer, now=now)
        tokens = exchange_code(
            document, target, str(config.get("client_secret") or ""), code,
            str(state.get("verifier") or ""),
        )
        payload = decode_payload(tokens["id_token"])
        verify_id_token(payload, target, str(state.get("nonce") or ""), now=now)
        email = email_from_userinfo(fetch_userinfo(document, tokens["access_token"]), payload)
        if not email_allowed(email, target):
            raise SSOFailure("e-mail fora da lista de permissão")
    except SSOFailure as error:
        return "", error.detail
    return email, ""


# Aliases para convergência de chamadas entre os painéis
def resolve_client_secret(path_or_dir: str) -> str:
    """Retorna apenas o segredo como string, lido do arquivo ou diretório."""
    if not path_or_dir:
        return ""
    if os.path.isdir(path_or_dir):
        path = secret_path(path_or_dir)
    else:
        path = path_or_dir
    return _read_secret_value(path)[0]


def has_client_secret(base_dir: str) -> bool:
    return bool(resolve_client_secret(base_dir))


save_client_secret = write_secret


def allowlist_is_empty(config: Dict[str, object]) -> bool:
    return not split_list(str(config.get("allowed_domains") or "")) and not split_list(
        str(config.get("allowed_emails") or "")
    )


def oidc_is_complete(config: Dict[str, object], secret_file_path: str) -> bool:
    c = _config_from(config)
    c.has_secret = bool(resolve_client_secret(secret_file_path))
    return c.oidc_is_on()


def active_provider(config: Dict[str, object], secret_file_path: str) -> str:
    if disabled_by_environment():
        return ""
    if not config:
        return ""
    c = _config_from(config)
    c.has_secret = bool(resolve_client_secret(secret_file_path))
    if c.oidc_is_on() and c.saml_is_on():
        return "both"
    if c.oidc_is_on():
        return "oidc"
    if c.saml_is_on():
        return "saml"
    return ""


def new_pkce_challenge() -> Tuple[str, str]:
    verifier = new_verifier()
    return verifier, challenge_for(verifier)


def consume_state(state: str, now: Optional[float] = None) -> bool:
    return not state_already_used(state, now)


def finish_callback(
    config: Dict[str, object],
    secret_file_path: str,
    query_state: str,
    code: str,
    query_error: str,
    state_cookie: str,
    now: Optional[float] = None,
) -> str:
    from . import session
    state = session.read_sso_state(state_cookie, now=now) if state_cookie else None
    params = {"state": query_state, "code": code}
    if query_error:
        params["error"] = query_error
    email, reason = finish_login(config=config, state=state, params=params, now=now)
    if not email:
        raise SSOFailure(reason)
    return email


SSOError = SSOFailure

