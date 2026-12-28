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
LIMITE_DE_CONEXOES = 64

# Segundos para um pedido chegar inteiro: linha, cabeçalhos e corpo. O tempo
# limite do soquete é por leitura, e um byte de cada vez segurava a conexão.
PRAZO_DO_PEDIDO = 60

_trava = threading.Lock()
_avisados: set = set()


def deve_avisar(chave: str, teto: int = 100) -> bool:
    """Uma linha de log por chave, e não uma por pedido; o total também tem teto."""
    with _trava:
        if chave in _avisados or len(_avisados) >= teto:
            return False
        _avisados.add(chave)
        return True


class ServidorComTeto(ThreadingHTTPServer):
    """Atende `limite` conexões de cada vez; a excedente recebe 503 e é fechada."""

    limite = LIMITE_DE_CONEXOES

    def __init__(self, *args, **kwargs):
        self._vagas = threading.BoundedSemaphore(self.limite)
        self._avisado_em: Optional[float] = None
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self._vagas.acquire(blocking=False):
            self._recusa_por_lotacao(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._vagas.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._vagas.release()

    def _recusa_por_lotacao(self, request):
        agora = time.monotonic()
        if self._avisado_em is None or agora - self._avisado_em >= 60:
            self._avisado_em = agora
            get_logger().warning(
                "[PAINEL] %d conexões abertas: as excedentes recebem 503", self.limite
            )
        try:
            request.settimeout(1)
            request.sendall(
                b"HTTP/1.0 503 Service Unavailable\r\nRetry-After: 5\r\n"
                b"Content-Length: 0\r\nConnection: close\r\n\r\n"
            )
        except OSError:
            # O cliente pode ter saído antes do 503. Ainda precisamos fechar o soquete.
            pass
        self.shutdown_request(request)


class LeituraComPrazo(io.RawIOBase):
    """Leitura de um soquete que termina num prazo, e não só numa pausa."""

    def __init__(self, conexao, prazo: float, por_leitura: Optional[float]):
        self._conexao = conexao
        self._limite = time.monotonic() + prazo
        self._por_leitura = por_leitura

    def readable(self) -> bool:
        return True

    def readinto(self, destino) -> int:
        resta = self._limite - time.monotonic()
        if resta <= 0:
            raise TimeoutError("o pedido não chegou inteiro no prazo")
        if self._por_leitura is not None:
            resta = min(resta, self._por_leitura)
        self._conexao.settimeout(resta)
        try:
            return self._conexao.recv_into(destino)
        finally:
            # A resposta é escrita com o tempo limite de sempre.
            self._conexao.settimeout(self._por_leitura)


def mesma_origem(cabecalhos, *, navegador: bool = False, com_sessao: bool = False) -> bool:
    """O POST veio desta mesma origem?

    `navegador`: entrou por uma porta de navegador (sessão ou formulário de
    entrada). `com_sessao`: quem age é o cookie, que o navegador anexa sozinho,
    e por isso sem prova de origem não passa.
    """
    origem = cabecalhos.get("Origin", "")
    site = cabecalhos.get("Sec-Fetch-Site", "")
    if origem == "null":
        return False
    # O `Sec-Fetch-Site` é escrito pelo navegador e a página não o altera: numa
    # porta de navegador vale mesmo com o `Host` trocado por um proxy no caminho.
    if navegador and site == "same-origin":
        return True
    if origem:
        try:
            return urlsplit(origem).netloc == cabecalhos.get("Host", "")
        except ValueError:
            return False
    if site:
        return site in ("same-origin", "none")
    # Cliente sem nenhum dos dois é script, sem sessão de ninguém para usar.
    return not com_sessao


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
    if not mesma_origem(headers, navegador=True):
        return False
    if method != "GET" or headers.get("Origin") or headers.get("Sec-Fetch-Site"):
        return True
    try:
        referer = urlsplit(headers.get("Referer", "")).netloc
    except ValueError:
        return False
    return bool(referer) and referer == headers.get("Host", "")


def nome_do_host(valor: str) -> str:
    """O nome de um `Host` (ou de uma URL), sem porta; "" quando não dá para ler."""
    texto = (valor or "").strip()
    try:
        nome = urlsplit(texto if "//" in texto else "//" + texto).hostname or ""
    except ValueError:
        return ""
    return nome.rstrip(".")


def le_nomes_permitidos(texto: str) -> Tuple[str, ...]:
    """`ALLOWED_HOSTS`: nomes separados por vírgula. `*` aceita qualquer um."""
    nomes = []
    for parte in (texto or "").split(","):
        parte = parte.strip()
        if parte:
            nomes.append("*" if parte == "*" else nome_do_host(parte))
    return tuple(n for n in nomes if n)


def host_aceito(
    cabecalho: str,
    permitidos: Iterable[str] = (),
    endereco_publico: Optional[Callable[[], str]] = None,
) -> bool:
    """O painel atende a este `Host`?

    Uma página num nome do atacante que passa a resolver para o painel (DNS
    rebinding) fala com ele como se fosse da mesma origem. Por isso só valem: um
    endereço IP, um nome sem ponto (`localhost`, o do serviço no compose), o
    nome público do acesso federado e os de `ALLOWED_HOSTS`.
    """
    if not cabecalho:
        return True  # cliente HTTP/1.0: navegador sempre manda o cabeçalho
    nome = nome_do_host(cabecalho)
    if not nome:
        return False
    if "." not in nome or nome.endswith(".localhost"):
        return True
    if "*" in permitidos or nome in permitidos:
        return True
    try:
        ipaddress.ip_address(nome)
        return True
    except ValueError:
        pass
    return endereco_publico is not None and nome == nome_do_host(endereco_publico())


def le_proxies_confiaveis(texto: str) -> tuple:
    """`TRUSTED_PROXIES`: endereços ou redes separados por vírgula."""
    redes = []
    for parte in (texto or "").split(","):
        parte = parte.strip()
        if not parte:
            continue
        try:
            redes.append(ipaddress.ip_network(parte, strict=False))
        except ValueError:
            raise ValueError(
                f"TRUSTED_PROXIES: {parte!r} não é um endereço IP nem uma rede "
                "(exemplo: 172.18.0.2 ou 172.18.0.0/16)"
            ) from None
    return tuple(redes)


def _le_endereco(texto: str):
    try:
        endereco = ipaddress.ip_address(texto.strip())
    except ValueError:
        return None
    return getattr(endereco, "ipv4_mapped", None) or endereco


def endereco_do_cliente(
    par: str, encaminhados: Optional[Iterable[str]], proxies: tuple = ()
) -> str:
    """O endereço que o freio conta: o da conexão, `par`, salvo atrás de um proxy listado.

    Só então o `X-Forwarded-For` é lido, e vale o último salto que não é ele
    mesmo um proxy: o que vem antes foi o visitante quem escreveu. Qualquer
    coisa que não seja endereço devolve `par`.
    """

    def e_proxy(endereco) -> bool:
        return any(endereco in rede for rede in proxies)

    origem = _le_endereco(par)
    if not proxies or origem is None or not e_proxy(origem):
        return par
    for salto in reversed(",".join(encaminhados or ()).split(",")):
        endereco = _le_endereco(salto)
        if endereco is None:
            break
        if not e_proxy(endereco):
            return str(endereco)
    return par
