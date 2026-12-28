"""O que chega da rede, conferido antes de qualquer rota.

Nada aqui sabe de senha ou de sessão: vale para qualquer visitante -- quantas
conexões ficam abertas, em quanto tempo um pedido tem de chegar, a que nomes o
painel atende, de que origem um POST pode vir e qual é o endereço de quem está do
outro lado de um proxy.
"""

import io
import ipaddress
import threading
import time
from http.server import ThreadingHTTPServer
from typing import Callable, Iterable, Optional, Tuple
from urllib.parse import urlsplit

from .logs import get_logger

# Conexões atendidas ao mesmo tempo. Cada uma segura uma thread e um descritor, e
# o mesmo processo sincroniza: sem teto, conexões mudas esgotavam os dois.
CONNECTION_CAP = 64

# Segundos para um pedido chegar inteiro: linha, cabeçalhos e corpo. O tempo
# limite do soquete é por leitura, e um byte de cada vez segurava a conexão.
REQUEST_DEADLINE = 60

_lock = threading.Lock()
_warned: set = set()


def should_warn(key: str, cap: int = 100) -> bool:
    """Uma linha de log por chave, e não uma por pedido; o total também tem teto."""
    with _lock:
        if key in _warned or len(_warned) >= cap:
            return False
        _warned.add(key)
        return True


class CappedServer(ThreadingHTTPServer):
    """Atende `limite` conexões de cada vez; a excedente recebe 503 e é fechada."""

    limit = CONNECTION_CAP

    def __init__(self, *args, **kwargs):
        self._slots = threading.BoundedSemaphore(self.limit)
        self._warned_at: Optional[float] = None
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            self._refuse_when_full(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def _refuse_when_full(self, request):
        now = time.monotonic()
        if self._warned_at is None or now - self._warned_at >= 60:
            self._warned_at = now
            get_logger().warning(
                "[DASHBOARD] %d conexões abertas: as excedentes recebem 503", self.limit
            )
        try:
            request.settimeout(1)
            request.sendall(
                b"HTTP/1.0 503 Service Unavailable\r\nRetry-After: 5\r\n"
                b"Content-Length: 0\r\nConnection: close\r\n\r\n"
            )
        except OSError:
            pass
        self.shutdown_request(request)


class DeadlineReader(io.RawIOBase):
    """Leitura de um soquete que termina num prazo, e não só numa pausa."""

    def __init__(self, connection, deadline: float, per_read: Optional[float]):
        self._connection = connection
        self._deadline = time.monotonic() + deadline
        self._per_read = per_read

    def readable(self) -> bool:
        return True

    def readinto(self, target) -> int:
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("o pedido não chegou inteiro no prazo")
        if self._per_read is not None:
            remaining = min(remaining, self._per_read)
        self._connection.settimeout(remaining)
        try:
            return self._connection.recv_into(target)
        finally:
            # A resposta é escrita com o tempo limite de sempre.
            self._connection.settimeout(self._per_read)


def same_origin(headers, *, browser: bool = False, with_session: bool = False) -> bool:
    """O POST veio desta mesma origem?

    `navegador`: entrou por uma porta de navegador (sessão ou formulário de
    entrada). `com_sessao`: quem age é o cookie, que o navegador anexa sozinho,
    e por isso sem prova de origem não passa.
    """
    origin = headers.get("Origin", "")
    site = headers.get("Sec-Fetch-Site", "")
    if origin == "null":
        return False
    # O `Sec-Fetch-Site` é escrito pelo navegador e a página não o altera: numa
    # porta de navegador vale mesmo com o `Host` trocado por um proxy no caminho.
    if browser and site == "same-origin":
        return True
    if origin:
        try:
            return urlsplit(origin).netloc == headers.get("Host", "")
        except ValueError:
            return False
    if site:
        return site in ("same-origin", "none")
    # Cliente sem nenhum dos dois é script, sem sessão de ninguém para usar.
    return not with_session


def cross_site_embed(headers) -> bool:
    """A page of another site loading this address as an image, frame or script.

    Followed links are top-level documents and pass: an identity provider's app
    tile may point straight at the start of the flow.
    """
    return (
        headers.get("Sec-Fetch-Site", "") in ("cross-site", "same-site")
        and headers.get("Sec-Fetch-Dest", "") != "document"
    )


def sign_out_allowed(method: str, headers) -> bool:
    """Whether this request may end the session.

    The session cookie is SameSite=Strict and another port of this host is the
    same site, so the origin decides. A GET must also prove it: over plain HTTP
    to a LAN address a browser sends no Origin and no Sec-Fetch, and a page that
    hides its Referer cannot be told from a typed address.
    """
    if not same_origin(headers, browser=True):
        return False
    if method != "GET" or headers.get("Origin") or headers.get("Sec-Fetch-Site"):
        return True
    try:
        referer = urlsplit(headers.get("Referer", "")).netloc
    except ValueError:
        return False
    return bool(referer) and referer == headers.get("Host", "")


def host_name(value: str) -> str:
    """O nome de um `Host` (ou de uma URL), sem porta; "" quando não dá para ler."""
    text = (value or "").strip()
    try:
        name = urlsplit(text if "//" in text else "//" + text).hostname or ""
    except ValueError:
        return ""
    return name.rstrip(".")


def parse_allowed_hosts(text: str) -> Tuple[str, ...]:
    """`ALLOWED_HOSTS`: nomes separados por vírgula. `*` aceita qualquer um."""
    names = []
    for part in (text or "").split(","):
        part = part.strip()
        if part:
            names.append("*" if part == "*" else host_name(part))
    return tuple(n for n in names if n)


def host_accepted(
    header: str,
    allowed: Iterable[str] = (),
    public_address: Optional[Callable[[], str]] = None,
) -> bool:
    """O painel atende a este `Host`?

    Uma página num nome do atacante que passa a resolver para o painel (DNS
    rebinding) fala com ele como se fosse da mesma origem. Por isso só valem: um
    endereço IP, um nome sem ponto (`localhost`, o do serviço no compose), o
    nome público do acesso federado e os de `ALLOWED_HOSTS`.
    """
    if not header:
        return True  # cliente HTTP/1.0: navegador sempre manda o cabeçalho
    name = host_name(header)
    if not name:
        return False
    if "." not in name or name.endswith(".localhost"):
        return True
    if "*" in allowed or name in allowed:
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        pass
    return public_address is not None and name == host_name(public_address())


def parse_trusted_proxies(text: str) -> tuple:
    """`TRUSTED_PROXIES`: endereços ou redes separados por vírgula."""
    redes = []
    for part in (text or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            redes.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            raise ValueError(
                f"TRUSTED_PROXIES: {part!r} não é um endereço IP nem uma rede "
                "(exemplo: 172.18.0.2 ou 172.18.0.0/16)"
            ) from None
    return tuple(redes)


def _parse_address(text: str):
    try:
        address = ipaddress.ip_address(text.strip())
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


def client_ip(
    peer: str, forwarded: Optional[Iterable[str]], proxies: tuple = ()
) -> str:
    """O endereço que o freio conta: o da conexão, `par`, salvo atrás de um proxy listado.

    Só então o `X-Forwarded-For` é lido, e vale o último salto que não é ele
    mesmo um proxy: o que vem antes foi o visitante quem escreveu. Qualquer
    coisa que não seja endereço devolve `par`.
    """

    def is_proxy(address) -> bool:
        return any(address in network for network in proxies)

    origin = _parse_address(peer)
    if not proxies or origin is None or not is_proxy(origin):
        return peer
    for hop in reversed(",".join(forwarded or ()).split(",")):
        address = _parse_address(hop)
        if address is None:
            break
        if not is_proxy(address):
            return str(address)
    return peer
