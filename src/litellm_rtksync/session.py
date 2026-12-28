"""Sessão do painel: um cookie assinado, emitido por um formulário de login.

O painel nasceu só com Basic Auth, e isso cobra três preços. O navegador abre um
diálogo próprio, fora da página, que não se pode estilizar nem traduzir; não há
logout, porque o navegador reenvia a credencial até fechar a janela; e qualquer
ferramenta que dirija um navegador trava no diálogo, que não é HTML.

O Basic Auth continua aceito — é o que faz `curl` e scripts funcionarem sem
sessão. O que muda é que agora existe uma segunda porta: um formulário que
entrega um cookie assinado.

O segredo que assina o cookie nasce a cada processo, em memória. Reiniciar o
serviço invalida as sessões abertas, o que é a escolha certa para um painel que
lê credenciais: não há sessão sobrevivendo a uma troca de senha ou a um
container recriado.
"""

import base64
import hashlib
import hmac
import secrets
import threading
import time
from typing import NamedTuple, Optional

from .identity import SESSION_COOKIE_NAME, STATE_COOKIE_NAME

# Oito horas: um turno de trabalho. Depois disso o operador entra de novo.
SESSION_TTL_SECONDS = 8 * 60 * 60

# O estado do SSO dura o tempo de escolher a conta no provedor, e não mais.
STATE_TTL_SECONDS = 600

# Sessões encerradas pelo "Sair", guardadas até a validade delas passar.
CLOSED_SESSIONS_CAP = 10_000

_SECRET = secrets.token_bytes(32)
CREDENTIALS_LOCK = threading.Lock()
_closed_sessions: dict = {}
_closed_sessions_lock = threading.Lock()


class Session(NamedTuple):
    """O que um cookie íntegro diz de quem o apresenta."""

    user: str
    # Aberta com a credencial de recuperação: é o "esqueci a senha".
    recovery: bool
    identifier: str
    expires: int


def invalidate_sessions() -> None:
    """Descarta cookies emitidos antes de uma troca de credenciais."""
    global _SECRET
    _SECRET = secrets.token_bytes(32)
    with _closed_sessions_lock:
        _closed_sessions.clear()


def _sign(payload: str) -> str:
    return hmac.new(
        _SECRET,
        f"session|{SESSION_COOKIE_NAME}|".encode("ascii") + payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _sign_state(payload: str) -> str:
    """Assinatura do cookie de estado, com o MESMO segredo e domínio separado.

    O segredo é um só — dois segredos seriam duas coisas para rodar e uma para
    esquecer. O prefixo é o que impede que um valor assinado para um dos dois
    cookies seja aceito como o outro: sem ele, um estado de SSO forjado poderia
    ser apresentado como cookie de sessão.
    """
    return hmac.new(
        _SECRET, b"sso-state|" + payload.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def _signature_matches(presented: str, expected: str) -> bool:
    """Compara em tempo constante e em BYTES, sem levantar com texto hostil.

    A comparação não pode vazar, pelo tempo que leva, quantos caracteres do
    início bateram. E tem de ser em bytes: o cabeçalho Cookie é decodificado em
    latin-1, e um único byte acima de 0x7f na assinatura faria `compare_digest`
    levantar TypeError — uma exceção não tratada numa rota pública, com o
    conteúdo escolhido pelo visitante.
    """
    return hmac.compare_digest(
        str(presented or "").encode("utf-8", "surrogatepass"),
        expected.encode("ascii"),
    )


def issue_session(user: str, now: Optional[float] = None, recovery: bool = False) -> str:
    """Devolve o valor do cookie para um usuário já autenticado.

    A carga é `usuario|identificador|porta|expira`: o identificador é o que o
    "Sair" encerra, e a porta vai assinada para ninguém se declarar em
    recuperação. Os três últimos campos saem daqui, e por isso o usuário pode
    conter `|`.
    """
    expires = int((now if now is not None else time.time()) + SESSION_TTL_SECONDS)
    port = "r" if recovery else "-"
    payload = f"{user}|{secrets.token_hex(16)}|{port}|{expires}"
    encoded = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")
    return f"{encoded}.{_sign(payload)}"


def read_session(value: str, now: Optional[float] = None) -> Optional[Session]:
    """A sessão do cookie, se íntegra, no prazo e não encerrada; senão None."""
    if not value or "." not in value:
        return None
    encoded, signature = value.rsplit(".", 1)
    try:
        payload = base64.urlsafe_b64decode(encoded.encode("ascii")).decode("utf-8")
    except Exception:
        return None
    if not _signature_matches(signature, _sign(payload)):
        return None
    parts = payload.rsplit("|", 3)
    if len(parts) != 4:
        return None
    user, identifier, port, expires = parts
    try:
        if float(expires) < (now if now is not None else time.time()):
            return None
    except ValueError:
        return None
    if not user or identifier in _closed_sessions:
        return None
    return Session(user, port == "r", identifier, int(float(expires)))


def session_user(value: str, now: Optional[float] = None) -> Optional[str]:
    """Devolve o usuário se o cookie vale, senão None."""
    opened = read_session(value, now)
    return opened.user if opened else None


def end_session(value: str, now: Optional[float] = None) -> None:
    """Encerra no servidor a sessão deste cookie; as outras continuam abertas.

    Só um cookie que ainda vale entra na lista: `POST /logout` é público, e sem
    isso qualquer um a encheria.
    """
    opened = read_session(value, now)
    if opened is None:
        return
    instant = now if now is not None else time.time()
    with _closed_sessions_lock:
        for expired_row in [i for i, expires in _closed_sessions.items() if expires < instant]:
            del _closed_sessions[expired_row]
        if len(_closed_sessions) < CLOSED_SESSIONS_CAP:
            _closed_sessions[opened.identifier] = opened.expires
            return
    # Lista cheia: derrubar todas é melhor que voltar a aceitar uma encerrada.
    invalidate_sessions()


def set_cookie_header(value: str, secure: bool = False) -> str:
    """Cookie de sessão: inacessível ao script da página e presa a este site.

    Sem `Secure` por padrão para desenvolvimento em loopback HTTP; com
    `seguro=True`, adiciona `; Secure` quando servido em HTTPS ou atrás de proxy.
    """
    s = "; Secure" if secure else ""
    return (
        f"{SESSION_COOKIE_NAME}={value}; Path=/; HttpOnly; SameSite=Strict; "
        f"Max-Age={SESSION_TTL_SECONDS}{s}"
    )


def clear_cookie_header(secure: bool = False) -> str:
    s = "; Secure" if secure else ""
    return (
        f"{SESSION_COOKIE_NAME}=; Path=/; Expires=Thu, 01 Jan 1970 00:00:00 GMT; "
        f"Max-Age=0; HttpOnly; SameSite=Strict{s}"
    )


def read_cookie(cookie_header: str, wanted_name: str) -> str:
    """Extrai um cookie pelo nome de um cabeçalho Cookie cru."""
    for part in (cookie_header or "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == wanted_name:
            return value
    return ""


def session_from_header(cookie_header: str) -> str:
    """Extrai o valor do nosso cookie de sessão de um cabeçalho Cookie cru."""
    return read_cookie(cookie_header, SESSION_COOKIE_NAME)


# --- Cookie de estado do SSO ------------------------------------------------
#
# Fica aqui, e não num módulo próprio, para que o segredo que assina continue
# sendo UM só por processo: dois segredos seriam duas superfícies para manter
# em dia, e a segunda é sempre a que alguém esquece de rotacionar.


def issue_sso_state(
    state: str, nonce: str, verifier: str, now: Optional[float] = None
) -> str:
    """Assina o estado da ida ao provedor de identidade.

    Os três valores nascem de `secrets.token_urlsafe`, que não produz `|`: o
    separador é seguro, e um valor que o contenha não sobreviveria à leitura.
    """
    expires = int(
        (now if now is not None else time.time()) + STATE_TTL_SECONDS
    )
    payload = f"{state}|{nonce}|{verifier}|{expires}"
    encoded = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")
    return f"{encoded}.{_sign_state(payload)}"


def read_sso_state(value: str, now: Optional[float] = None) -> Optional[dict]:
    """Devolve o estado se o cookie for íntegro e estiver no prazo, senão None."""
    if not value or "." not in value:
        return None
    encoded, signature = value.rsplit(".", 1)
    try:
        payload = base64.urlsafe_b64decode(encoded.encode("ascii")).decode("utf-8")
    except Exception:
        return None
    if not _signature_matches(signature, _sign_state(payload)):
        return None
    parts = payload.split("|")
    if len(parts) != 4:
        return None
    state, nonce, verifier, expires = parts
    try:
        if float(expires) < (now if now is not None else time.time()):
            return None
    except ValueError:
        return None
    if not state or not nonce or not verifier:
        return None
    return {"state": state, "nonce": nonce, "verifier": verifier}


def set_state_cookie_header(value: str, secure: bool = False) -> str:
    """Cookie de estado do SSO: `Lax`, curto e restrito ao caminho do fluxo.

    NÃO pode ser `SameSite=Strict` como o de sessão: a volta do provedor é uma
    navegação vinda de outro site, e um cookie `Strict` simplesmente não é
    enviado nela — a falha apareceria como "login que não funciona", sem erro
    nenhum na tela. Sem `Secure` no loopback, mas com `; Secure` quando em HTTPS.
    """
    s = "; Secure" if secure else ""
    return (
        f"{STATE_COOKIE_NAME}={value}; Path=/sso/; HttpOnly; SameSite=Lax; "
        f"Max-Age={STATE_TTL_SECONDS}{s}"
    )


def clear_state_cookie_header(secure: bool = False) -> str:
    """Consumo de uso único: o mesmo `Path` do cookie, ou o navegador não o apaga."""
    s = "; Secure" if secure else ""
    return (
        f"{STATE_COOKIE_NAME}=; Path=/sso/; Expires=Thu, 01 Jan 1970 00:00:00 GMT; "
        f"Max-Age=0; HttpOnly; SameSite=Lax{s}"
    )


def state_from_header(cookie_header: str) -> str:
    return read_cookie(cookie_header, STATE_COOKIE_NAME)
