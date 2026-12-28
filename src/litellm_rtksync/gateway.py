"""Domínio: tudo o que este sincronizador sabe sobre o gateway a que se liga.

Este é o ÚNICO módulo do pacote onde a divergência entre os três irmãos é
legítima e fica. Painel, render, sessão, SSO e i18n são o mesmo texto nos três;
o que muda é o que existe atrás deste arquivo — aqui um proxy com API HTTP e
Postgres, nos irmãos um SQLite no disco do gateway.

Ele reúne o que antes morava em três módulos separados (`client.py`, `limits.py`
e `engine.py`). Separados, eles eram três nomes de arquivo que os irmãos não
tinham, e enquanto os nomes fossem diferentes nenhum teste conseguia afirmar que
o resto era igual.

Por que API e não banco: o gateway guarda o estado em Postgres via Prisma, e o
schema muda entre versões — as tabelas de token, time, credencial e modelo já
mudaram de forma mais de uma vez. Escrever direto na tabela ignoraria os
invariantes que o proxy aplica e quebraria a cada atualização. A API
administrativa é o contrato público, e é ela que este sincronizador usa.

Somente leitura: nada aqui altera chave, limite ou modelo.
"""

import http.client
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from .config import Settings
from .credential_check import (
    STATE_INVALID,
    STATE_RATE_LIMITED,
    STATE_UNREACHABLE,
    STATE_VALID,
    check_api_key,
)
from .identity import GATEWAY_NAME, PRODUCT_NAME
from . import legacy
from .logs import get_logger
from .messages import Joined, Message
from .models import RegisteredModelRecord, VirtualKeyRecord, summarize


# ---------------------------------------------------------------------------
# Cliente da API administrativa
# ---------------------------------------------------------------------------
DEFAULT_TIMEOUT_SECONDS = 10.0
USER_AGENT = f"{PRODUCT_NAME}/1.0"

# As duas rotas pelas quais o cliente reconhece a API administrativa. Sem elas
# não há o que inspecionar; `/model/info` e `/router/settings` continuam
# tolerantes, porque faltam em instalações legítimas.
ADMIN_ROUTES = ("/key/list", "/team/list")

# O servidor respondeu HTTP, mas a rota não existe nele. Medido: 404 no
# componente `gateway` de uma implantação dividida e no litellm-rs; 501 no
# litellm-gateway rodando sozinho.
NO_ADMIN_API_STATUSES = (404, 501)
REFUSED_CREDENTIAL_STATUSES = (401, 403)

# O que fazer quando o endereço responde e a API administrativa não está lá.
NO_ADMIN_API_GUIDANCE = Message("engine.no_admin_api_hint")


# Até onde a paginação de /key/list caminha: com 100 chaves por página, um
# milhão de chaves. Passou disso, é o proxy que não sabe onde a lista acaba.
PAGE_LIMIT = 10_000

# Teto de uma resposta. Uma página de chaves ou o cadastro de modelos ficam
# muito abaixo disto; o que passa é outro servidor, ou um proxy com defeito.
BODY_LIMIT = 32 * 1024 * 1024

# Quanto um ciclo pode levar somando todas as leituras: o intervalo entre
# ciclos, e nunca menos que isto (o /health chama cada provedor de verdade).
MIN_CYCLE_DEADLINE = 300.0
DEADLINE_EXCEEDED = Message("engine.deadline")

# Por thread: o painel pergunta de outra thread enquanto o ciclo lê, e não
# herda o prazo dele.
_DEADLINE = threading.local()


@contextmanager
def read_deadline(seconds: float):
    """Toda leitura do proxy feita neste bloco, nesta thread, divide um prazo só."""
    previous = getattr(_DEADLINE, "end", None)
    _DEADLINE.end = time.monotonic() + seconds
    try:
        yield
    finally:
        _DEADLINE.end = previous


def time_left() -> Optional[float]:
    """Segundos até o fim do prazo em curso; ``None`` fora de um ciclo."""
    end = getattr(_DEADLINE, "end", None)
    return None if end is None else end - time.monotonic()


def _read_body(path: str, response: Any, status: int) -> bytes:
    """O corpo, em pedaços: para no teto e no fim do prazo, sem esperar o resto."""
    # `read1` faz uma leitura de rede por vez; o `read(n)` esperaria os n bytes
    # inteiros, e um proxy que manda um byte de cada vez não soltaria a conta.
    read = response.read1 if isinstance(response, http.client.HTTPResponse) else response.read
    parts: List[bytes] = []
    total = 0
    while True:
        remaining = time_left()
        if remaining is not None and remaining <= 0:
            raise GatewayError(Joined([path, DEADLINE_EXCEEDED]))
        part = read(65536)
        if not part:
            break
        total += len(part)
        if total > BODY_LIMIT:
            raise GatewayError(
                Message("engine.too_large", path=path, size=BODY_LIMIT // (1024 * 1024)), status=status)
        parts.append(part)
    if getattr(response, "length", None):
        # O `read1` não acusa o corpo que termina antes do anunciado.
        raise http.client.IncompleteRead(b"".join(parts), response.length)
    return b"".join(parts)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Não segue redirecionamento: o 3xx volta como erro HTTP.

    O `urllib` reenvia os cabeçalhos da requisição ao destino de um 3xx, o
    `Authorization` inclusive. Seguir entregaria a master key a quem o proxy
    apontou — outro host, outro esquema — sem ninguém ter decidido isso.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# O envio padrão do cliente: o mesmo do `urlopen`, menos o redirecionamento.
_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirect).open


class GatewayError(RuntimeError):
    """Falha ao falar com o proxy. Carrega o status para o chamador decidir.

    `status` é o da resposta HTTP, quando houve uma; `None` quer dizer que não
    houve resposta nenhuma (sem conexão, tempo esgotado).
    """

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


class GatewayClient:
    """Leitura do estado administrativo do proxy deste gateway.

    Só faz GET. Este sincronizador relata e valida; quem altera limite, chave ou
    modelo é o operador, pelas telas do próprio gateway.
    """

    def __init__(
        self,
        base_url: str,
        master_key: str = "",
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        opener: Optional[Any] = None,
    ):
        self.base_url = (base_url or "").rstrip("/")
        self.master_key = master_key or ""
        self.timeout = timeout
        self.opener = opener
        # Rotas administrativas cuja leitura MAIS RECENTE desmentiu o endereço:
        # credencial recusada, API ausente, redirecionamento ou resposta fora do
        # formato. O painel pergunta `health()` de outra thread enquanto o ciclo
        # lê, daí a trava.
        self._disproven_routes: set = set()
        self._lock = threading.Lock()

    # -- transporte ---------------------------------------------------------

    def _get(
        self, path: str, params: Optional[Dict[str, Any]] = None, timeout: Optional[float] = None
    ) -> Any:
        probe_timeout = timeout or self.timeout
        remaining = time_left()
        if remaining is not None:
            if remaining <= 0:
                raise GatewayError(Joined([path, DEADLINE_EXCEEDED]))
            probe_timeout = min(probe_timeout, remaining)
        url = f"{self.base_url}{path}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        send = self.opener or _NO_REDIRECT_OPENER
        try:
            # Dentro do `try`: um endereço que o `urllib` não aceita levanta já
            # aqui, e o `health()` responde "não" em vez de levantar junto.
            request = urllib.request.Request(url, method="GET")
            request.add_header("User-Agent", USER_AGENT)
            if self.master_key:
                request.add_header("Authorization", f"Bearer {self.master_key}")
            with send(request, timeout=probe_timeout) as response:
                status = getattr(response, "status", 200)
                body = _read_body(path, response, status).decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            if 300 <= e.code < 400:
                # A master key viaja no cabeçalho desta requisição; o destino do
                # redirecionamento não a recebe.
                target = e.headers.get("Location") if e.headers else None
                # O `Location` é texto de quem respondeu, e vai para o log: sem
                # caractere de controle (quebra de linha de cabeçalho dobrado,
                # sequência de escape de terminal) ele não forja nem pinta linha.
                target = ("".join(c if c.isprintable() else "?" for c in str(target))[:DETAIL_LIMIT]
                           if target else Message("engine.redirect_without_target"))
                raise GatewayError(
                    Message("engine.redirected", path=path, target=target, status=e.code),
                    status=e.code,
                ) from e
            if e.code in NO_ADMIN_API_STATUSES and path in ADMIN_ROUTES:
                # O servidor respondeu: dizer "inacessível" mandaria o operador
                # olhar a rede quando o que está errado é o endereço.
                raise GatewayError(
                    Message("engine.no_admin_api", path=path, status=e.code,
                            hint=NO_ADMIN_API_GUIDANCE),
                    status=e.code,
                ) from e
            # 401 aqui quase sempre significa master key errada, e dizer isso
            # poupa o operador de procurar o erro no lugar errado.
            detail = Message("engine.master_key_refused") if e.code in REFUSED_CREDENTIAL_STATUSES else str(e)
            raise GatewayError(Joined([path, detail]), status=e.code) from e
        except (ValueError, http.client.InvalidURL) as e:
            # O `http.client` recusa um cabeçalho com quebra de linha e escreve o
            # VALOR inteiro na mensagem ("Invalid header value b'Bearer ...'"):
            # é a master key. Daqui sai só o tipo do erro, e sem encadear o
            # original — a mensagem dele iria parar no log e no histórico.
            # `InvalidURL` é o endereço com espaço ou caractere de controle:
            # também recusado antes da rede, e não uma resposta que não é HTTP.
            raise GatewayError(Message("engine.request_not_built", path=path, error=type(e).__name__)) from None
        except (urllib.error.URLError, OSError) as e:
            remaining = time_left()
            if remaining is not None and remaining <= 0:
                raise GatewayError(Joined([path, DEADLINE_EXCEEDED])) from e
            raise GatewayError(Message("engine.unreachable", path=path, error=str(e))) from e
        except http.client.HTTPException as e:
            # Algo atendeu na porta e não falou HTTP, ou cortou a resposta no
            # meio. Só o tipo: o texto do erro é o que o outro lado mandou.
            raise GatewayError(Message("engine.not_http", path=path, error=type(e).__name__)) from None

        if not body.strip():
            return {}
        try:
            return json.loads(body)
        except ValueError as e:
            # O status viaja junto: quem chamou precisa saber que houve resposta
            # HTTP, e não queda de conexão.
            raise GatewayError(Message("engine.not_json", path=path, error=str(e)), status=status) from e

    def _read_admin_route(self, path: str, params: Optional[Dict[str, Any]], has_expected_shape) -> Any:
        """GET numa rota administrativa, conferindo que quem respondeu é a API.

        Um servidor qualquer que devolva 200 com corpo vazio ou JSON genérico
        fazia o ciclo relatar "zero chaves" com tudo verde. Aqui a resposta
        precisa ter a forma da API administrativa, e o resultado da leitura fica
        anotado para o `health()` — que é o que o `/healthz` e o cartão do
        painel perguntam.
        """
        try:
            data = self._get(path, params)
        except GatewayError as e:
            # Só o que o liveliness não enxerga: o servidor respondeu HTTP e
            # mesmo assim não serviu a leitura (2xx sem formato, 3xx que não é
            # seguido, credencial recusada, API ausente). Queda de conexão e
            # erro 5xx ficam de fora — o primeiro o liveliness já acusa, o
            # segundo é do proxy certo, em dificuldade.
            if e.status is not None and (
                e.status in REFUSED_CREDENTIAL_STATUSES
                or e.status in NO_ADMIN_API_STATUSES
                or 200 <= e.status < 400
            ):
                self._record_read(path, disproven=True)
            raise
        if not has_expected_shape(data):
            self._record_read(path, disproven=True)
            raise GatewayError(Message("engine.wrong_shape", path=path), status=200)
        self._record_read(path, disproven=False)
        return data

    def _record_read(self, path: str, disproven: bool) -> None:
        with self._lock:
            if disproven:
                self._disproven_routes.add(path)
            else:
                self._disproven_routes.discard(path)

    # -- leitura ------------------------------------------------------------

    def health(self) -> bool:
        """Se o proxy responde E a última leitura administrativa não o desmentiu.

        O `/health/liveliness` é público no gateway: responde 200 com master key
        errada, e responde 200 no componente que não tem a API administrativa.
        Sozinho, ele deixava o `/healthz` em 200 e o cartão em ONLINE enquanto
        todo ciclo falhava. Por isso a resposta também é "não" enquanto a
        leitura mais recente de `/key/list` ou de `/team/list` tiver falhado por
        credencial recusada (401/403), API administrativa ausente (404/501),
        redirecionamento (3xx) ou resposta fora do formato; volta a ser "sim"
        quando essa leitura dá certo. Antes de qualquer leitura administrativa
        vale só o liveliness.
        """
        with self._lock:
            if self._disproven_routes:
                return False
        try:
            self._get("/health/liveliness")
        except GatewayError:
            return False
        # De novo: uma leitura administrativa pode ter sido recusada enquanto o
        # liveliness respondia.
        with self._lock:
            return not self._disproven_routes

    def list_keys(self, page_size: int = 100) -> List[Dict[str, Any]]:
        """Chaves virtuais. Pagina até o fim, porque o padrão da API é parcial."""
        keys: List[Dict[str, Any]] = []
        page = 1
        previous_batch: Optional[List[Any]] = None
        while True:
            # Lista vazia é estado normal (instalação sem chave); a AUSÊNCIA da
            # lista é outro servidor respondendo no lugar do proxy.
            data = self._read_admin_route(
                "/key/list",
                {"page": page, "size": page_size, "return_full_object": "true"},
                lambda d: isinstance(d, dict) and isinstance(d.get("keys"), list),
            )
            batch = data["keys"]
            if not batch:
                break
            if batch == previous_batch:
                # O proxy não atendeu o parâmetro `page`. Seguir adiante juntaria
                # as mesmas chaves, página após página, até o teto.
                self._record_read("/key/list", disproven=True)
                raise GatewayError(Message("engine.same_page", path="/key/list", page=page), status=200)
            previous_batch = batch
            # Com return_full_object a API devolve objetos; sem ele, strings.
            objects = [k for k in batch if isinstance(k, dict)]
            if not objects:
                # Página só de identificadores: o proxy TEM chaves e não atendeu
                # o `return_full_object`. Descartá-las todas era relatar "zero
                # chaves" com tudo verde. Os identificadores não vão na mensagem.
                self._record_read("/key/list", disproven=True)
                raise GatewayError(
                    Message("engine.keys_without_fields", path="/key/list", count=len(batch)), status=200)
            keys.extend(objects)
            total_pages = data.get("total_pages") or 1
            try:
                last_page = int(total_pages)
            except (TypeError, ValueError, OverflowError):
                # Texto, lista, infinito ou NaN onde a API põe o número de
                # páginas. Só o tipo: o valor é o que o outro lado mandou.
                self._record_read("/key/list", disproven=True)
                raise GatewayError(
                    Message("engine.bad_total_pages", path="/key/list", type=type(total_pages).__name__),
                    status=200,
                ) from None
            if page >= last_page:
                break
            if page >= PAGE_LIMIT:
                # Um total de páginas absurdo com páginas sempre cheias não tem
                # fim, e o ciclo segura a trava do motor enquanto caminha.
                self._record_read("/key/list", disproven=True)
                raise GatewayError(
                    Message("engine.too_many_pages", path="/key/list", pages=str(total_pages)[:20],
                            limit=PAGE_LIMIT),
                    status=200,
                )
            page += 1
        return keys

    def list_teams(self) -> List[Dict[str, Any]]:
        data = self._read_admin_route(
            "/team/list",
            None,
            lambda d: isinstance(d, list)
            or (isinstance(d, dict) and isinstance(d.get("teams"), list)),
        )
        if isinstance(data, list):
            return [t for t in data if isinstance(t, dict)]
        return [t for t in data["teams"] if isinstance(t, dict)]

    def list_models(self) -> List[Dict[str, Any]]:
        """Modelos cadastrados, com `litellm_params` (onde mora a chave real).

        Uma instalação sem modelo nenhum é estado normal — e o gateway responde
        **500** a esta rota nesse caso, não 200 com lista vazia. Tratar isso
        como falha derrubaria o ciclo inteiro de uma instalação recém-criada,
        então a ausência de modelos vira exatamente o que é: nenhum modelo.
        """
        try:
            data = self._get("/model/info")
        except GatewayError as e:
            if e.status in (404, 500):
                return []
            raise
        return self._list_from_body("/model/info", data, "data")

    def router_settings(self) -> Dict[str, Any]:
        """Configuração corrente do roteador — é de onde saem os fallbacks.

        Devolve só `current_values`: o resto da resposta é metadado de formulário
        (tipo, descrição, opções de cada campo) que serve à tela de administração
        do próprio gateway e não a este painel.

        Proxy antigo não tem a rota, e proxy sem roteador iniciado responde 500.
        Nos dois casos a resposta honesta é "nenhum fallback declarado", e não
        derrubar a página: quem some é o conteúdo do cartão, nunca o cartão.
        """
        try:
            data = self._get("/router/settings")
        except GatewayError as e:
            if e.status in (404, 405, 500):
                return {}
            raise
        if not isinstance(data, dict):
            return {}
        values = data.get("current_values")
        return values if isinstance(values, dict) else {}

    def health_check(self, timeout: Optional[float] = None) -> Dict[str, Any]:
        """Veredito do PRÓPRIO proxy sobre cada modelo cadastrado.

        Por que esta rota existe no cliente: o `/model/info` **remove** o campo
        `api_key` da resposta — `remove_sensitive_info_from_deployment` faz
        `deployment_dict["litellm_params"].pop("api_key", None)` antes de
        qualquer mascaramento. Não é mascarado, é removido; nem o segredo nem
        uma referência `os.environ/NOME` chegam aqui. Logo, validar a chave de
        um modelo a partir do cadastro é impossível por construção.

        Quem tem o segredo é o proxy. O `/health` faz ele mesmo uma chamada real
        a cada provedor e devolve o resultado por `model_id`. O veredito passa a
        vir de quem pode emiti-lo, em vez de a tela dizer "não verificada" para
        sempre.

        Custo: uma chamada real por modelo a cada execução. Fica sob
        `CREDENTIAL_CHECK_ENABLED`, como o resto da validação viva.

        O timeout é próprio porque esta rota fala com N provedores numa
        requisição só; o padrão de 10 s do cliente serve para leitura de
        cadastro, não para isso.
        """
        try:
            data = self._get("/health", timeout=timeout)
        except GatewayError as e:
            # Versão sem a rota, ou proxy ocupado: ausência de veredito é um
            # estado legítimo e não pode derrubar o ciclo inteiro.
            if e.status in (404, 405):
                return {}
            raise
        return data if isinstance(data, dict) else {}

    def list_credentials(self) -> List[Dict[str, Any]]:
        """Credenciais nomeadas e reutilizáveis (a tabela de credenciais)."""
        try:
            data = self._get("/credentials")
        except GatewayError as e:
            # Versões anteriores à tabela de credenciais não expõem a rota.
            if e.status == 404:
                return []
            raise
        return self._list_from_body("/credentials", data, "credentials")

    @staticmethod
    def _list_from_body(path: str, data: Any, field_name: str) -> List[Dict[str, Any]]:
        """A lista `campo` de um corpo que precisa ser um objeto JSON.

        Um corpo que chegava como lista, texto ou número levantava
        AttributeError aqui, e a fronteira do ciclo dava o ciclo inteiro por
        perdido. Agora é a leitura desta rota que falha, com o nome dela.
        """
        if not data:
            return []
        items = data.get(field_name, []) if isinstance(data, dict) else None
        if items is None and isinstance(data, dict):
            return []
        if not isinstance(items, list):
            raise GatewayError(Message("engine.not_a_list", path=path, list=field_name), status=200)
        return [item for item in items if isinstance(item, dict)]


# ---------------------------------------------------------------------------
# Coerência da hierarquia de limites
#
# O gateway aceita limite em três níveis — chave virtual, time e o padrão da
# plataforma — e **não recusa** um limite de chave maior que o do time que a
# contém. O resultado é um limite que existe no cadastro e não vale na prática:
# quem impõe é sempre o teto mais restritivo encontrado no caminho da
# requisição. Um time com `rpm_limit=60` e uma chave com `rpm_limit=600` não
# entrega 600; o operador acha que configurou 600 e recebe 60, sem nada dizer o
# contrário. Aqui os níveis são comparados e cada incoerência é nomeada; nada é
# corrigido, porque mexer no limite de alguém é decisão do operador.
# ---------------------------------------------------------------------------

# Campos que existem nos três níveis e para os quais "menor é mais restritivo".
CAP_FIELDS = ("tpm_limit", "rpm_limit", "max_parallel_requests", "max_budget")

SEVERITY_INCOHERENT = "incoherent"
SEVERITY_UNCAPPED = "uncapped"
SEVERITY_OK = "ok"

# Nível que declara o limite, no achado de limite zero.
LEVEL_KEY = "key"
LEVEL_TEAM = "team"
LEVEL_PLATFORM = "padrão da plataforma"


@dataclass
class Finding:
    """Uma incoerência entre dois níveis, já em linguagem de operador."""

    key_alias: str
    team_alias: str
    field_name: str
    key_value: Optional[float]
    cap_value: Optional[float]
    cap_level: str
    severity: str
    subject: str = LEVEL_KEY

    @property
    def message(self) -> str:
        if self.key_value == 0:
            # Limite ZERO declarado: não é incoerência entre níveis, é um nível
            # que fecha a passagem sozinho.
            which = "engine.zero_team" if self.cap_level == LEVEL_TEAM else "engine.zero_key"
            return Message(which, field=self.field_name, alias=self.key_alias)
        if self.severity == SEVERITY_UNCAPPED:
            return Message("engine.no_cap", field=self.field_name, alias=self.key_alias,
                           value=_format_limit(self.key_value))
        if self.cap_level == LEVEL_PLATFORM:
            # PLATFORM_* is this synchronizer's own policy: no gateway applies it.
            which = "engine.above_platform_team" if self.subject == LEVEL_TEAM else "engine.above_platform_key"
            return Message(which, field=self.field_name, alias=self.key_alias,
                           value=_format_limit(self.key_value), cap=_format_limit(self.cap_value))
        # The only level left is the team of the key.
        return Message("engine.above_team", field=self.field_name, alias=self.key_alias, team=self.team_alias,
                       value=_format_limit(self.key_value), cap=_format_limit(self.cap_value))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "keyAlias": self.key_alias,
            "teamAlias": self.team_alias,
            "field": self.field_name,
            "keyValue": self.key_value,
            "capValue": self.cap_value,
            "capLevel": self.cap_level,
            "severity": self.severity,
            "message": self.message,
        }


@dataclass
class CoherenceReport:
    finding_count: List[Finding] = field(default_factory=list)
    keys_checked: int = 0

    @property
    def coherent(self) -> bool:
        return not any(a.severity == SEVERITY_INCOHERENT for a in self.finding_count)

    def by_severity(self, severity: str) -> List[Finding]:
        return [a for a in self.finding_count if a.severity == severity]


def _format_limit(value: Optional[float]) -> str:
    if value is None:
        return "sem limite"
    if float(value).is_integer():
        return str(int(value))
    return f"{value:g}"


def _as_number(value: Any) -> Optional[float]:
    """Converte para número, tratando ausência e texto vazio como "sem limite".

    Zero NÃO é ausência: é limite zero declarado. Medido contra o gateway
    1.115.0, uma chave com `max_budget: 0` recebe HTTP 422 ("Budget has been
    exceeded") e uma com `rpm_limit: 0` recebe HTTP 429 em toda requisição.
    Devolver `None` aqui fazia a chave que não passa nada aparecer sem achado.
    """
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        # OverflowError: um inteiro que não cabe num float.
        return None
    # NaN não é limite: `nan < 0` é falso, e o achado saía como "declara nan".
    return None if number != number or number < 0 else number


def _display_name(record: Dict[str, Any], *keys: str) -> str:
    """Nome legível de um registro, sem jamais devolver a credencial inteira."""
    for key in keys:
        value = record.get(key)
        if not value:
            continue
        if key == "token":
            # Sem apelido, o unico identificador e o proprio token. Ele serve
            # para o operador reconhecer a linha, nao para ser copiado: vai
            # mascarado, como no painel.
            text = str(value)
            return f"…{text[-6:]}" if len(text) > 6 else Message("engine.unnamed")
        return str(value)
    return Message("engine.unnamed")


def evaluate(
    keys: List[Dict[str, Any]],
    teams: List[Dict[str, Any]],
    platform_default: Optional[Dict[str, Any]] = None,
) -> CoherenceReport:
    """Compara cada chave com o time dela e com o padrão da plataforma.

    A regra é uma só, aplicada campo a campo: **o valor de um nível nunca pode
    ser maior que o do nível acima**. Quando a chave não pertence a time algum,
    o teto é o padrão da plataforma; quando também não há padrão, o caso é
    relatado como "sem teto" — não é erro, é uma escolha que merece ser vista.
    """
    # O teto da plataforma é configuração DESTE sincronizador (`PLATFORM_*`),
    # não campo do gateway: ali zero continua sendo "sem teto declarado".
    default = {
        field_name: _as_number(value) or None
        for field_name, value in (platform_default or {}).items()
    }
    by_team = {str(t.get("team_id")): t for t in teams if t.get("team_id")}
    report = CoherenceReport()

    for key in keys:
        report.keys_checked += 1
        key_name = _display_name(key, "key_alias", "key_name", "token")
        team = by_team.get(str(key.get("team_id") or ""))
        if team:
            cap = team
            level = "team"
            cap_owner = _display_name(team, "team_alias", "team_id")
        else:
            cap = default
            level = LEVEL_PLATFORM
            cap_owner = "plataforma"

        for field_name in CAP_FIELDS:
            key_limit = _as_number(key.get(field_name))
            if key_limit is None:
                # Chave sem limite herda o de cima; nada a comparar.
                continue
            if key_limit == 0:
                # Zero é o achado mais grave que há: nada passa por esta chave.
                report.finding_count.append(
                    Finding(key_name, cap_owner, field_name, key_limit, key_limit,
                           LEVEL_KEY, SEVERITY_INCOHERENT)
                )
                continue
            cap_limit = _as_number(cap.get(field_name))
            if cap_limit is None:
                report.finding_count.append(
                    Finding(key_name, cap_owner, field_name, key_limit, None, level,
                           SEVERITY_UNCAPPED)
                )
                continue
            if key_limit > cap_limit:
                report.finding_count.append(
                    Finding(key_name, cap_owner, field_name, key_limit, cap_limit,
                           level, SEVERITY_INCOHERENT)
                )

    # Um time também não pode exceder o padrão da plataforma.
    for team in teams:
        team_name = _display_name(team, "team_alias", "team_id")
        for field_name in CAP_FIELDS:
            team_limit = _as_number(team.get(field_name))
            if team_limit == 0:
                report.finding_count.append(
                    Finding(team_name, team_name, field_name, team_limit, team_limit,
                           LEVEL_TEAM, SEVERITY_INCOHERENT)
                )
                continue
            default_limit = _as_number(default.get(field_name))
            if team_limit is None or default_limit is None:
                continue
            if team_limit > default_limit:
                report.finding_count.append(
                    Finding(team_name, "plataforma", field_name, team_limit, default_limit,
                           LEVEL_PLATFORM, SEVERITY_INCOHERENT, subject=LEVEL_TEAM)
                )

    return report


# ---------------------------------------------------------------------------
# Motor de inspeção
#
# Os irmãos **renovam** credenciais OAuth, porque o gateway deles guarda tokens
# que expiram e que só alguém de fora percebe quando morrem. Este gateway não
# tem OAuth de consumidor — as credenciais são chaves de provedor no cadastro de
# modelos e chaves virtuais emitidas pelo próprio proxy.
#
# Então aqui não há o que renovar; há o que **verificar**, e três coisas que
# ninguém verifica sozinho:
#
# 1. uma chave virtual expira em silêncio, e a requisição só falha depois;
# 2. uma chave de provedor cadastrada num modelo pode ter sido revogada, e o
#    proxy só descobre na hora de usar;
# 3. um limite de chave maior que o do time existe no cadastro e não vale na
#    prática — o gateway aceita a configuração sem reclamar.
# ---------------------------------------------------------------------------

ERROR_PREFIXES = {"FAILURE", "ERROR", *legacy.ERROR_TAGS}
WARNING_PREFIXES = {"WARNING", "WARN", *legacy.WARNING_TAGS}

# Quanto do erro do gateway cabe na tela. O `/health` devolve o traceback
# inteiro do proxy junto com a mensagem do provedor; a primeira linha é a que
# diz o que aconteceu, o resto é ruído para quem opera.
DETAIL_LIMIT = 160


def _classify_gateway_error(error: Any) -> Dict[str, str]:
    """Traduz o erro que o `/health` do gateway devolve para um estado da tela.

    Conservador de propósito: só chama de RECUSADA o que o provedor disse ser
    problema de autenticação. Qualquer outra falha vira "desconhecido", porque
    marcar de inválida uma chave boa manda o operador trocar a credencial errada.
    """
    text = str(error or "").strip()

    # SÓ o cabeçalho entra na classificação. O `/health` cola o traceback do
    # proxy depois da mensagem, e um traceback tem números de linha: uma falha
    # qualquer cujo rastro passe por `File "...", line 401` viraria "chave
    # recusada" na tela, e o operador iria trocar uma credencial que estava boa.
    header = re.split(r"stack trace|traceback \(most recent call last\)", text,
                         maxsplit=1, flags=re.IGNORECASE)[0]
    lowered = header.lower()
    # One line: a provider answers with JSON spread over several.
    first_line = " ".join(header.split())[:DETAIL_LIMIT] or Message("engine.no_detail")

    if ("authenticationerror" in lowered
            or "invalid api key" in lowered
            or "invalid_api_key" in lowered
            or "api key not valid" in lowered
            or "unauthorized" in lowered):
        return {"state": STATE_INVALID, "detail": first_line}
    limited = {"state": STATE_RATE_LIMITED,
                "detail": Message("engine.gateway_rate_limited", detail=first_line)}
    if "ratelimiterror" in lowered or "rate limit" in lowered:
        return limited
    if ("apiconnectionerror" in lowered or "connection" in lowered
            or "timeout" in lowered or "timed out" in lowered):
        return {"state": STATE_UNREACHABLE,
                "detail": Message("engine.gateway_unreachable", detail=first_line)}
    # A bare status code comes last, as a whole number: a port, an address or an
    # object id can hold the same digits.
    if re.search(r"\b401\b", lowered):
        return {"state": STATE_INVALID, "detail": first_line}
    if re.search(r"\b429\b", lowered):
        return limited
    return {"state": "unknown",
            "detail": Message("engine.gateway_unexplained", detail=first_line)}


def log_msg(prefix: str, text: str):
    """Nível segue o prefixo: com LOG_LEVEL=WARNING a falha continua aparecendo."""
    logger = get_logger()
    target = str(prefix).upper()
    # The logger writes the level itself: a tag that repeats it says nothing.
    message = text if target in ("INFO", "ERROR", "WARNING") else f"[{prefix}] {text}"
    if target in ERROR_PREFIXES:
        logger.error(message)
    elif target in WARNING_PREFIXES:
        logger.warning(message)
    else:
        logger.info(message)


# The counters of a cycle. One that could not be read is listed in the summary's
# "unknown": its 0 there is a placeholder, not a count.
COUNTERS = ("keys", "teams", "models", "expiring", "invalid_credentials", "limit_findings")


def status_counters(cycle: Dict[str, Any]) -> Dict[str, Any]:
    """The counters as /api/status gives them: null for what the last cycle could not count.

    Before the first cycle nothing has been counted, so all of them are null.
    """
    unknown = cycle.get("unknown", ()) if cycle else COUNTERS
    fields = {"keys": "keys", "teams": "teams", "models": "models", "expiring": "expiring",
              "invalidCredentials": "invalid_credentials", "limitFindings": "limit_findings"}
    counters = {field: None if name in unknown else cycle.get(name, 0) for field, name in fields.items()}
    return {"lastCycleFailed": not cycle.get("success", True), **counters}


def card_counters(cycle: Dict[str, Any], live: Dict[str, int]) -> Dict[str, Any]:
    """The counters of the cards on the page.

    What the last cycle could not count is taken from `live`, the totals of the
    tables that could be read now; what neither knows is None, shown as a dash.
    """
    return dict(cycle, **{name: live.get(name) for name in cycle.get("unknown") or ()})


class SyncEngine:
    def __init__(self, settings: Settings, client: GatewayClient = None):
        self.settings = settings
        self.client = client or GatewayClient(
            settings.litellm_url, settings.master_key, timeout=settings.validation_timeout
        )
        # O botao da tela e o cron chamam esta mesma instancia, e o servidor web
        # atende em threads. Um ciclo por vez.
        self._lock = threading.Lock()

    def sync_all(self) -> Dict[str, Any]:
        with self._lock:
            try:
                with read_deadline(max(MIN_CYCLE_DEADLINE, self.settings.sync_interval)):
                    return self._sync_all_locked()
            except Exception as e:
                # Fronteira do ciclo. Payload malformado ou tipo inesperado é um
                # ciclo que falhou, e não a morte de quem o conduz: o agendador,
                # o laço do daemon e o botão da tela chamam todos por aqui.
                detail = " ".join(str(e).split())[:DETAIL_LIMIT]
                error = Message("engine.unexpected_error", type=type(e).__name__, detail=detail)
                log_msg("FAILURE", f"Ciclo interrompido por {error}")
                return {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "success": False,
                    "keys": 0,
                    "teams": 0,
                    "models": 0,
                    "expiring": 0,
                    "invalid_credentials": 0,
                    "limit_findings": 0,
                    "unknown": list(COUNTERS),
                    "details": [],
                    "errors": [Message("engine.cycle", error=error)],
                }

    def _sync_all_locked(self) -> Dict[str, Any]:
        now = datetime.now(timezone.utc).isoformat()
        digest: Dict[str, Any] = {
            "timestamp": now,
            "success": True,
            "keys": 0,
            "teams": 0,
            "models": 0,
            "expiring": 0,
            "invalid_credentials": 0,
            "limit_findings": 0,
            "unknown": [],
            "details": [],
            "errors": [],
        }

        # Cada leitura degrada por conta própria. Uma rota indisponível numa
        # versão do proxy não pode apagar o que as outras já responderam — o
        # ciclo diz o que conseguiu ver e o que não conseguiu.
        raw_keys = self._read(Message("engine.read_keys"), self.client.list_keys, digest,
                                  ("keys", "expiring", "limit_findings"))
        teams = self._read(Message("engine.read_teams"), self.client.list_teams, digest,
                          ("teams", "limit_findings"))
        raw_models = self._read(Message("engine.read_models"), self.client.list_models, digest,
                                   ("models", "invalid_credentials"))

        if raw_keys is None and teams is None and raw_models is None:
            # Nada respondeu: o proxy está fora, e não há o que relatar.
            digest["success"] = False
            return digest

        raw_keys = raw_keys or []
        teams = teams or []
        raw_models = raw_models or []

        keys = [VirtualKeyRecord(k) for k in raw_keys]
        models = [RegisteredModelRecord(m) for m in raw_models]
        digest["keys"] = len(keys)
        digest["teams"] = len(teams)
        digest["models"] = len(models)
        if "keys" not in digest["unknown"]:
            # A count per state of keys nobody listed would be zeros that mean unknown.
            digest["summary"] = summarize(keys, self.settings.refresh_margin)

        log_msg("INFO", f"Inspecionando {len(keys)} chave(s), {len(teams)} time(s) e "
                        f"{len(models)} modelo(s) em {self.settings.litellm_url}")

        # 1. Chaves virtuais perto do fim ou já vencidas.
        for key in keys:
            state = key.health_status(self.settings.refresh_margin)
            detail = {"kind": "key", "name": key.alias, "status": state, "actions": []}
            if state in ("expiring_soon", "expired", "blocked", "over_budget"):
                if state in ("expiring_soon", "expired"):
                    digest["expiring"] += 1
                note = {
                    "expiring_soon": Message("engine.expiring_soon"),
                    "expired": Message("engine.expired"),
                    "blocked": Message("engine.blocked"),
                    "over_budget": Message("engine.over_budget"),
                }[state]
                if state == "blocked" and not key.blocked:
                    # O estado veio de limite zero (rpm, tpm ou paralelismo), e
                    # não do campo `blocked`: quem for procurar a chave bloqueada
                    # na tela do proxy não a encontra.
                    note = Message("engine.zero_limit")
                detail["actions"].append(note)
                log_msg("WARNING" if state != "expired" else "FAILURE",
                        f"[key · {key.alias}] {note}")
            digest["details"].append(detail)

        # 2. Chaves de provedor declaradas nos modelos.
        if self.settings.validate_credentials:
            self._check_models(models, digest)

        # 3. Coerencia dos limites.
        report = evaluate(raw_keys, teams, self.settings.platform_caps())
        for finding in report.by_severity(SEVERITY_INCOHERENT):
            digest["limit_findings"] += 1
            log_msg("WARNING", f"[limit] {finding.message}")
            digest["details"].append(
                {"kind": "limit", "name": finding.key_alias, "status": finding.severity,
                 "actions": [finding.message]}
            )

        if digest["errors"]:
            digest["success"] = False
        return digest

    def _read(self, label: str, reader, digest: Dict[str, Any], feeds: Tuple[str, ...]):
        """Executa uma leitura, registrando a falha em vez de propagá-la."""
        try:
            return reader()
        except GatewayError as e:
            log_msg("FAILURE", f"Não foi possível ler {label}: {e}")
            digest["errors"].append(Joined([label, e.args[0]]))
            digest["unknown"].extend(name for name in feeds if name not in digest["unknown"])
            return None

    def _gateway_verdicts(
        self, models: List[RegisteredModelRecord]
    ) -> Optional[Dict[str, Dict[str, str]]]:
        """Pergunta ao proxy o que ELE acha de cada modelo, por `model_id`.

        Existe porque a pergunta não tem resposta deste lado: o `/model/info`
        remove `api_key` da resposta, então o cadastro nunca traz o segredo nem
        a referência de ambiente. Quem consegue testar a chave é quem a tem — o
        proxy. Esta função traduz o `/health` dele para o mesmo vocabulário de
        estados que a sonda local usa, para que a tela não precise saber de onde
        veio o veredito.
        """
        if not models:
            return {}
        # Uma requisição só, mas ela fala com N provedores: o timeout da leitura
        # de cadastro não serve aqui, e estourar transformaria um ciclo inteiro
        # em erro por causa de um provedor lento.
        probe_timeout = max(30.0, self.settings.validation_timeout * len(models))
        try:
            health = self.client.health_check(timeout=probe_timeout)
        except GatewayError as e:
            log_msg("WARNING", f"Não foi possível obter o veredito do gateway: {e}")
            return None
        if "healthy_endpoints" not in health and "unhealthy_endpoints" not in health:
            # No /health route, or an answer in another format: nobody was judged.
            return None

        verdicts: Dict[str, Dict[str, str]] = {}
        for item in health.get("healthy_endpoints") or []:
            if isinstance(item, dict) and item.get("model_id"):
                verdicts[str(item["model_id"])] = {
                    "state": STATE_VALID,
                    "detail": Message("engine.accepted_by_gateway"),
                }
        for item in health.get("unhealthy_endpoints") or []:
            if not isinstance(item, dict) or not item.get("model_id"):
                continue
            verdicts[str(item["model_id"])] = _classify_gateway_error(item.get("error"))
        return verdicts

    def _check_models(self, models: List[RegisteredModelRecord], digest: Dict[str, Any]) -> None:
        # Só vale a pena perguntar ao gateway se houver modelo cujo segredo este
        # lado não enxerga — que, com o gateway atual, é todo modelo.
        hidden_models = [m for m in models if m.key_is_env_reference or not m.api_key]
        verdicts = self._gateway_verdicts(hidden_models) if hidden_models else {}
        if verdicts is None:
            # How many keys the providers refuse is unknown, which is not zero.
            digest.setdefault("unknown", []).append("invalid_credentials")
            verdicts = {}

        for model in models:
            # Deployments can share a name: the id is what tells them apart.
            detail = {"kind": "model", "name": model.name, "model_id": model.model_id,
                       "status": "unknown", "actions": []}
            if model.key_is_env_reference or not model.api_key:
                verdict = verdicts.get(model.model_id)
                if not verdict:
                    # Sem veredito de ninguém: a chave não está no cadastro e o
                    # gateway não respondeu por este modelo. Dizer "inválida"
                    # seria inventar; "não verificada" é o que de fato houve.
                    detail["status"] = "not_checked"
                    detail["actions"].append(Message("engine.no_verdict"))
                    digest["details"].append(detail)
                    continue
                detail["status"] = verdict["state"]
                if verdict["state"] == STATE_INVALID:
                    digest["invalid_credentials"] += 1
                    note = Message("engine.key_refused", detail=verdict["detail"])
                    detail["actions"].append(note)
                    log_msg("FAILURE", f"[model · {model.name}] {note}")
                else:
                    detail["actions"].append(verdict["detail"])
                digest["details"].append(detail)
                continue

            remaining = time_left()
            if remaining is not None and remaining <= 0:
                detail["status"] = "not_checked"
                detail["actions"].append(DEADLINE_EXCEEDED)
                digest["details"].append(detail)
                continue
            result = check_api_key(
                model.provider,
                model.api_key,
                base_url=model.api_base,
                timeout=self.settings.validation_timeout if remaining is None
                else min(self.settings.validation_timeout, remaining),
            )
            detail["status"] = result.state
            if result.state == STATE_INVALID:
                digest["invalid_credentials"] += 1
                note = Message("engine.key_refused", detail=result.detail)
                detail["actions"].append(note)
                log_msg("FAILURE", f"[model · {model.name}] {note}")
            elif result.state == STATE_RATE_LIMITED:
                detail["actions"].append(Message("engine.probe_rate_limited", detail=result.detail))
            elif result.state == STATE_UNREACHABLE:
                detail["actions"].append(Message("engine.probe_unreachable", detail=result.detail))
            else:
                detail["actions"].append(Message("engine.probe_accepted", detail=result.detail))
            digest["details"].append(detail)


# ---------------------------------------------------------------------------
# Combos de resiliência, na forma deste gateway
# ---------------------------------------------------------------------------

# Os três tipos de fallback do roteador do gateway, na ordem em que a tela os
# mostra. O valor é a CHAVE de tradução do rótulo; `general` não tem rótulo
# porque é o caso comum e nomear o óbvio só ocupa a linha.
FALLBACK_KINDS = (
    ("fallbacks", "general", ""),
    ("context_window_fallbacks", "context_window", "combos.kind_context_window"),
    ("content_policy_fallbacks", "content_policy", "combos.kind_content_policy"),
)


def fallback_combos(router_settings: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Combos de resiliência do gateway, que aqui se chamam FALLBACKS.

    O conceito existe e é exatamente o mesmo dos irmãos: um modelo principal e
    a cascata que assume quando ele falha. O que muda é o nome e o lugar — no
    gateway daqui isso mora em `router_settings`, e chega por `GET /router/settings`
    na forma `[{"modelo-principal": ["reserva-1", "reserva-2"]}]`.

    São três listas distintas, e juntá-las numa só sem dizer qual é qual seria
    mentira: `context_window_fallbacks` só dispara quando a janela estoura e
    `content_policy_fallbacks` só quando a política recusa. O tipo viaja no
    registro para a tela poder marcá-lo.
    """
    combos: List[Dict[str, Any]] = []
    if not isinstance(router_settings, dict):
        return combos
    for field_name, kind, label in FALLBACK_KINDS:
        entries = router_settings.get(field_name)
        if isinstance(entries, dict):
            entries = [entries]
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            for principal, backups in entry.items():
                if isinstance(backups, str):
                    backups = [backups]
                if not isinstance(backups, list):
                    continue
                combos.append({
                    "name": str(principal),
                    "models": [str(m) for m in backups],
                    "kind": kind,
                    "kindLabelKey": label,
                })
    return combos
