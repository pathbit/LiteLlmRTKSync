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
from .identidade import NOME_DO_GATEWAY, NOME_DO_PRODUTO
from .logs import get_logger
from .messages import Joined, Message
from .models import RegisteredModelRecord, VirtualKeyRecord, summarize


# ---------------------------------------------------------------------------
# Cliente da API administrativa
# ---------------------------------------------------------------------------
DEFAULT_TIMEOUT_SECONDS = 10.0
USER_AGENT = f"{NOME_DO_PRODUTO}/1.0"

# As duas rotas pelas quais o cliente reconhece a API administrativa. Sem elas
# não há o que inspecionar; `/model/info` e `/router/settings` continuam
# tolerantes, porque faltam em instalações legítimas.
ROTAS_ADMINISTRATIVAS = ("/key/list", "/team/list")

# O servidor respondeu HTTP, mas a rota não existe nele. Medido: 404 no
# componente `gateway` de uma implantação dividida e no litellm-rs; 501 no
# litellm-gateway rodando sozinho.
STATUS_SEM_API_ADMINISTRATIVA = (404, 501)
STATUS_DE_CREDENCIAL_RECUSADA = (401, 403)

# O que fazer quando o endereço responde e a API administrativa não está lá.
ORIENTACAO_SEM_API_ADMINISTRATIVA = Message("engine.no_admin_api_hint")


# Até onde a paginação de /key/list caminha: com 100 chaves por página, um
# milhão de chaves. Passou disso, é o proxy que não sabe onde a lista acaba.
LIMITE_DE_PAGINAS = 10_000

# Teto de uma resposta. Uma página de chaves ou o cadastro de modelos ficam
# muito abaixo disto; o que passa é outro servidor, ou um proxy com defeito.
LIMITE_DO_CORPO = 32 * 1024 * 1024

# Quanto um ciclo pode levar somando todas as leituras: o intervalo entre
# ciclos, e nunca menos que isto (o /health chama cada provedor de verdade).
PRAZO_MINIMO_DO_CICLO = 300.0
PRAZO_ESGOTADO = Message("engine.deadline")

# Por thread: o painel pergunta de outra thread enquanto o ciclo lê, e não
# herda o prazo dele.
_PRAZO = threading.local()


@contextmanager
def prazo_de_leitura(segundos: float):
    """Toda leitura do proxy feita neste bloco, nesta thread, divide um prazo só."""
    anterior = getattr(_PRAZO, "fim", None)
    _PRAZO.fim = time.monotonic() + segundos
    try:
        yield
    finally:
        _PRAZO.fim = anterior


def resta_do_prazo() -> Optional[float]:
    """Segundos até o fim do prazo em curso; ``None`` fora de um ciclo."""
    fim = getattr(_PRAZO, "fim", None)
    return None if fim is None else fim - time.monotonic()


def _ler_corpo(caminho: str, resposta: Any, status: int) -> bytes:
    """O corpo, em pedaços: para no teto e no fim do prazo, sem esperar o resto."""
    # `read1` faz uma leitura de rede por vez; o `read(n)` esperaria os n bytes
    # inteiros, e um proxy que manda um byte de cada vez não soltaria a conta.
    ler = resposta.read1 if isinstance(resposta, http.client.HTTPResponse) else resposta.read
    partes: List[bytes] = []
    total = 0
    while True:
        resta = resta_do_prazo()
        if resta is not None and resta <= 0:
            raise GatewayError(Joined([caminho, PRAZO_ESGOTADO]))
        parte = ler(65536)
        if not parte:
            break
        total += len(parte)
        if total > LIMITE_DO_CORPO:
            raise GatewayError(
                Message("engine.too_large", path=caminho, size=LIMITE_DO_CORPO // (1024 * 1024)), status=status)
        partes.append(parte)
    if getattr(resposta, "length", None):
        # O `read1` não acusa o corpo que termina antes do anunciado.
        raise http.client.IncompleteRead(b"".join(partes), resposta.length)
    return b"".join(partes)


class _SemRedirecionamento(urllib.request.HTTPRedirectHandler):
    """Não segue redirecionamento: o 3xx volta como erro HTTP.

    O `urllib` reenvia os cabeçalhos da requisição ao destino de um 3xx, o
    `Authorization` inclusive. Seguir entregaria a master key a quem o proxy
    apontou — outro host, outro esquema — sem ninguém ter decidido isso.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# O envio padrão do cliente: o mesmo do `urlopen`, menos o redirecionamento.
_ABRIR_SEM_REDIRECIONAR = urllib.request.build_opener(_SemRedirecionamento).open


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
        self._rotas_desmentidas: set = set()
        self._trava = threading.Lock()

    # -- transporte ---------------------------------------------------------

    def _get(
        self, path: str, params: Optional[Dict[str, Any]] = None, timeout: Optional[float] = None
    ) -> Any:
        limite = timeout or self.timeout
        resta = resta_do_prazo()
        if resta is not None:
            if resta <= 0:
                raise GatewayError(Joined([path, PRAZO_ESGOTADO]))
            limite = min(limite, resta)
        url = f"{self.base_url}{path}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        send = self.opener or _ABRIR_SEM_REDIRECIONAR
        try:
            # Dentro do `try`: um endereço que o `urllib` não aceita levanta já
            # aqui, e o `health()` responde "não" em vez de levantar junto.
            request = urllib.request.Request(url, method="GET")
            request.add_header("User-Agent", USER_AGENT)
            if self.master_key:
                request.add_header("Authorization", f"Bearer {self.master_key}")
            with send(request, timeout=limite) as resposta:
                status = getattr(resposta, "status", 200)
                corpo = _ler_corpo(path, resposta, status).decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            if 300 <= e.code < 400:
                # A master key viaja no cabeçalho desta requisição; o destino do
                # redirecionamento não a recebe.
                destino = e.headers.get("Location") if e.headers else None
                # O `Location` é texto de quem respondeu, e vai para o log: sem
                # caractere de controle (quebra de linha de cabeçalho dobrado,
                # sequência de escape de terminal) ele não forja nem pinta linha.
                destino = ("".join(c if c.isprintable() else "?" for c in str(destino))[:LIMITE_DO_DETALHE]
                           if destino else Message("engine.redirect_without_target"))
                raise GatewayError(
                    Message("engine.redirected", path=path, target=destino, status=e.code),
                    status=e.code,
                ) from e
            if e.code in STATUS_SEM_API_ADMINISTRATIVA and path in ROTAS_ADMINISTRATIVAS:
                # O servidor respondeu: dizer "inacessível" mandaria o operador
                # olhar a rede quando o que está errado é o endereço.
                raise GatewayError(
                    Message("engine.no_admin_api", path=path, status=e.code,
                            hint=ORIENTACAO_SEM_API_ADMINISTRATIVA),
                    status=e.code,
                ) from e
            # 401 aqui quase sempre significa master key errada, e dizer isso
            # poupa o operador de procurar o erro no lugar errado.
            detalhe = Message("engine.master_key_refused") if e.code in STATUS_DE_CREDENCIAL_RECUSADA else str(e)
            raise GatewayError(Joined([path, detalhe]), status=e.code) from e
        except (ValueError, http.client.InvalidURL) as e:
            # O `http.client` recusa um cabeçalho com quebra de linha e escreve o
            # VALOR inteiro na mensagem ("Invalid header value b'Bearer ...'"):
            # é a master key. Daqui sai só o tipo do erro, e sem encadear o
            # original — a mensagem dele iria parar no log e no histórico.
            # `InvalidURL` é o endereço com espaço ou caractere de controle:
            # também recusado antes da rede, e não uma resposta que não é HTTP.
            raise GatewayError(Message("engine.request_not_built", path=path, error=type(e).__name__)) from None
        except (urllib.error.URLError, OSError) as e:
            resta = resta_do_prazo()
            if resta is not None and resta <= 0:
                raise GatewayError(Joined([path, PRAZO_ESGOTADO])) from e
            raise GatewayError(Message("engine.unreachable", path=path, error=str(e))) from e
        except http.client.HTTPException as e:
            # Algo atendeu na porta e não falou HTTP, ou cortou a resposta no
            # meio. Só o tipo: o texto do erro é o que o outro lado mandou.
            raise GatewayError(Message("engine.not_http", path=path, error=type(e).__name__)) from None

        if not corpo.strip():
            return {}
        try:
            return json.loads(corpo)
        except ValueError as e:
            # O status viaja junto: quem chamou precisa saber que houve resposta
            # HTTP, e não queda de conexão.
            raise GatewayError(Message("engine.not_json", path=path, error=str(e)), status=status) from e

    def _ler_rota_administrativa(self, path: str, params: Optional[Dict[str, Any]], tem_o_formato) -> Any:
        """GET numa rota administrativa, conferindo que quem respondeu é a API.

        Um servidor qualquer que devolva 200 com corpo vazio ou JSON genérico
        fazia o ciclo relatar "zero chaves" com tudo verde. Aqui a resposta
        precisa ter a forma da API administrativa, e o resultado da leitura fica
        anotado para o `health()` — que é o que o `/healthz` e o cartão do
        painel perguntam.
        """
        try:
            dados = self._get(path, params)
        except GatewayError as e:
            # Só o que o liveliness não enxerga: o servidor respondeu HTTP e
            # mesmo assim não serviu a leitura (2xx sem formato, 3xx que não é
            # seguido, credencial recusada, API ausente). Queda de conexão e
            # erro 5xx ficam de fora — o primeiro o liveliness já acusa, o
            # segundo é do proxy certo, em dificuldade.
            if e.status is not None and (
                e.status in STATUS_DE_CREDENCIAL_RECUSADA
                or e.status in STATUS_SEM_API_ADMINISTRATIVA
                or 200 <= e.status < 400
            ):
                self._anotar_leitura(path, desmentida=True)
            raise
        if not tem_o_formato(dados):
            self._anotar_leitura(path, desmentida=True)
            raise GatewayError(Message("engine.wrong_shape", path=path), status=200)
        self._anotar_leitura(path, desmentida=False)
        return dados

    def _anotar_leitura(self, path: str, desmentida: bool) -> None:
        with self._trava:
            if desmentida:
                self._rotas_desmentidas.add(path)
            else:
                self._rotas_desmentidas.discard(path)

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
        with self._trava:
            if self._rotas_desmentidas:
                return False
        try:
            self._get("/health/liveliness")
        except GatewayError:
            return False
        # De novo: uma leitura administrativa pode ter sido recusada enquanto o
        # liveliness respondia.
        with self._trava:
            return not self._rotas_desmentidas

    def list_keys(self, page_size: int = 100) -> List[Dict[str, Any]]:
        """Chaves virtuais. Pagina até o fim, porque o padrão da API é parcial."""
        chaves: List[Dict[str, Any]] = []
        pagina = 1
        lote_anterior: Optional[List[Any]] = None
        while True:
            # Lista vazia é estado normal (instalação sem chave); a AUSÊNCIA da
            # lista é outro servidor respondendo no lugar do proxy.
            dados = self._ler_rota_administrativa(
                "/key/list",
                {"page": pagina, "size": page_size, "return_full_object": "true"},
                lambda d: isinstance(d, dict) and isinstance(d.get("keys"), list),
            )
            lote = dados["keys"]
            if not lote:
                break
            if lote == lote_anterior:
                # O proxy não atendeu o parâmetro `page`. Seguir adiante juntaria
                # as mesmas chaves, página após página, até o teto.
                self._anotar_leitura("/key/list", desmentida=True)
                raise GatewayError(Message("engine.same_page", path="/key/list", page=pagina), status=200)
            lote_anterior = lote
            # Com return_full_object a API devolve objetos; sem ele, strings.
            objetos = [k for k in lote if isinstance(k, dict)]
            if not objetos:
                # Página só de identificadores: o proxy TEM chaves e não atendeu
                # o `return_full_object`. Descartá-las todas era relatar "zero
                # chaves" com tudo verde. Os identificadores não vão na mensagem.
                self._anotar_leitura("/key/list", desmentida=True)
                raise GatewayError(
                    Message("engine.keys_without_fields", path="/key/list", count=len(lote)), status=200)
            chaves.extend(objetos)
            total_paginas = dados.get("total_pages") or 1
            try:
                ultima_pagina = int(total_paginas)
            except (TypeError, ValueError, OverflowError):
                # Texto, lista, infinito ou NaN onde a API põe o número de
                # páginas. Só o tipo: o valor é o que o outro lado mandou.
                self._anotar_leitura("/key/list", desmentida=True)
                raise GatewayError(
                    Message("engine.bad_total_pages", path="/key/list", type=type(total_paginas).__name__),
                    status=200,
                ) from None
            if pagina >= ultima_pagina:
                break
            if pagina >= LIMITE_DE_PAGINAS:
                # Um total de páginas absurdo com páginas sempre cheias não tem
                # fim, e o ciclo segura a trava do motor enquanto caminha.
                self._anotar_leitura("/key/list", desmentida=True)
                raise GatewayError(
                    Message("engine.too_many_pages", path="/key/list", pages=str(total_paginas)[:20],
                            limit=LIMITE_DE_PAGINAS),
                    status=200,
                )
            pagina += 1
        return chaves

    def list_teams(self) -> List[Dict[str, Any]]:
        dados = self._ler_rota_administrativa(
            "/team/list",
            None,
            lambda d: isinstance(d, list)
            or (isinstance(d, dict) and isinstance(d.get("teams"), list)),
        )
        if isinstance(dados, list):
            return [t for t in dados if isinstance(t, dict)]
        return [t for t in dados["teams"] if isinstance(t, dict)]

    def list_models(self) -> List[Dict[str, Any]]:
        """Modelos cadastrados, com `litellm_params` (onde mora a chave real).

        Uma instalação sem modelo nenhum é estado normal — e o gateway responde
        **500** a esta rota nesse caso, não 200 com lista vazia. Tratar isso
        como falha derrubaria o ciclo inteiro de uma instalação recém-criada,
        então a ausência de modelos vira exatamente o que é: nenhum modelo.
        """
        try:
            dados = self._get("/model/info")
        except GatewayError as e:
            if e.status in (404, 500):
                return []
            raise
        return self._lista_do_corpo("/model/info", dados, "data")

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
            dados = self._get("/router/settings")
        except GatewayError as e:
            if e.status in (404, 405, 500):
                return {}
            raise
        if not isinstance(dados, dict):
            return {}
        valores = dados.get("current_values")
        return valores if isinstance(valores, dict) else {}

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
            dados = self._get("/health", timeout=timeout)
        except GatewayError as e:
            # Versão sem a rota, ou proxy ocupado: ausência de veredito é um
            # estado legítimo e não pode derrubar o ciclo inteiro.
            if e.status in (404, 405):
                return {}
            raise
        return dados if isinstance(dados, dict) else {}

    def list_credentials(self) -> List[Dict[str, Any]]:
        """Credenciais nomeadas e reutilizáveis (a tabela de credenciais)."""
        try:
            dados = self._get("/credentials")
        except GatewayError as e:
            # Versões anteriores à tabela de credenciais não expõem a rota.
            if e.status == 404:
                return []
            raise
        return self._lista_do_corpo("/credentials", dados, "credentials")

    @staticmethod
    def _lista_do_corpo(path: str, dados: Any, campo: str) -> List[Dict[str, Any]]:
        """A lista `campo` de um corpo que precisa ser um objeto JSON.

        Um corpo que chegava como lista, texto ou número levantava
        AttributeError aqui, e a fronteira do ciclo dava o ciclo inteiro por
        perdido. Agora é a leitura desta rota que falha, com o nome dela.
        """
        if not dados:
            return []
        itens = dados.get(campo, []) if isinstance(dados, dict) else None
        if itens is None and isinstance(dados, dict):
            return []
        if not isinstance(itens, list):
            raise GatewayError(Message("engine.not_a_list", path=path, list=campo), status=200)
        return [item for item in itens if isinstance(item, dict)]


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
CAMPOS_DE_TETO = ("tpm_limit", "rpm_limit", "max_parallel_requests", "max_budget")

SEVERIDADE_INCOERENTE = "incoerente"
SEVERIDADE_SEM_TETO = "sem_teto"
SEVERIDADE_OK = "ok"

# Nível que declara o limite, no achado de limite zero.
NIVEL_CHAVE = "chave"
NIVEL_TIME = "time"
NIVEL_PLATAFORMA = "padrão da plataforma"


@dataclass
class Achado:
    """Uma incoerência entre dois níveis, já em linguagem de operador."""

    key_alias: str
    team_alias: str
    campo: str
    valor_da_chave: Optional[float]
    valor_do_teto: Optional[float]
    nivel_do_teto: str
    severidade: str
    sujeito: str = NIVEL_CHAVE

    @property
    def mensagem(self) -> str:
        if self.valor_da_chave == 0:
            # Limite ZERO declarado: não é incoerência entre níveis, é um nível
            # que fecha a passagem sozinho.
            which = "engine.zero_team" if self.nivel_do_teto == NIVEL_TIME else "engine.zero_key"
            return Message(which, field=self.campo, alias=self.key_alias)
        if self.severidade == SEVERIDADE_SEM_TETO:
            return Message("engine.no_cap", field=self.campo, alias=self.key_alias,
                           value=_formatar(self.valor_da_chave))
        if self.nivel_do_teto == NIVEL_PLATAFORMA:
            # PLATFORM_* is this synchronizer's own policy: no gateway applies it.
            which = "engine.above_platform_team" if self.sujeito == NIVEL_TIME else "engine.above_platform_key"
            return Message(which, field=self.campo, alias=self.key_alias,
                           value=_formatar(self.valor_da_chave), cap=_formatar(self.valor_do_teto))
        # The only level left is the team of the key.
        return Message("engine.above_team", field=self.campo, alias=self.key_alias, team=self.team_alias,
                       value=_formatar(self.valor_da_chave), cap=_formatar(self.valor_do_teto))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "keyAlias": self.key_alias,
            "teamAlias": self.team_alias,
            "field": self.campo,
            "keyValue": self.valor_da_chave,
            "capValue": self.valor_do_teto,
            "capLevel": self.nivel_do_teto,
            "severity": self.severidade,
            "message": self.mensagem,
        }


@dataclass
class Relatorio:
    achados: List[Achado] = field(default_factory=list)
    chaves_avaliadas: int = 0

    @property
    def coerente(self) -> bool:
        return not any(a.severidade == SEVERIDADE_INCOERENTE for a in self.achados)

    def por_severidade(self, severidade: str) -> List[Achado]:
        return [a for a in self.achados if a.severidade == severidade]


def _formatar(valor: Optional[float]) -> str:
    if valor is None:
        return "sem limite"
    if float(valor).is_integer():
        return str(int(valor))
    return f"{valor:g}"


def _numero(valor: Any) -> Optional[float]:
    """Converte para número, tratando ausência e texto vazio como "sem limite".

    Zero NÃO é ausência: é limite zero declarado. Medido contra o gateway
    1.115.0, uma chave com `max_budget: 0` recebe HTTP 422 ("Budget has been
    exceeded") e uma com `rpm_limit: 0` recebe HTTP 429 em toda requisição.
    Devolver `None` aqui fazia a chave que não passa nada aparecer sem achado.
    """
    if valor is None or valor == "" or isinstance(valor, bool):
        return None
    try:
        numero = float(valor)
    except (TypeError, ValueError, OverflowError):
        # OverflowError: um inteiro que não cabe num float.
        return None
    # NaN não é limite: `nan < 0` é falso, e o achado saía como "declara nan".
    return None if numero != numero or numero < 0 else numero


def _identificar(registro: Dict[str, Any], *chaves: str) -> str:
    """Nome legível de um registro, sem jamais devolver a credencial inteira."""
    for chave in chaves:
        valor = registro.get(chave)
        if not valor:
            continue
        if chave == "token":
            # Sem apelido, o unico identificador e o proprio token. Ele serve
            # para o operador reconhecer a linha, nao para ser copiado: vai
            # mascarado, como no painel.
            texto = str(valor)
            return f"…{texto[-6:]}" if len(texto) > 6 else Message("engine.unnamed")
        return str(valor)
    return Message("engine.unnamed")


def avaliar(
    chaves: List[Dict[str, Any]],
    times: List[Dict[str, Any]],
    padrao_da_plataforma: Optional[Dict[str, Any]] = None,
) -> Relatorio:
    """Compara cada chave com o time dela e com o padrão da plataforma.

    A regra é uma só, aplicada campo a campo: **o valor de um nível nunca pode
    ser maior que o do nível acima**. Quando a chave não pertence a time algum,
    o teto é o padrão da plataforma; quando também não há padrão, o caso é
    relatado como "sem teto" — não é erro, é uma escolha que merece ser vista.
    """
    # O teto da plataforma é configuração DESTE sincronizador (`PLATFORM_*`),
    # não campo do gateway: ali zero continua sendo "sem teto declarado".
    padrao = {
        campo: _numero(valor) or None
        for campo, valor in (padrao_da_plataforma or {}).items()
    }
    por_time = {str(t.get("team_id")): t for t in times if t.get("team_id")}
    relatorio = Relatorio()

    for chave in chaves:
        relatorio.chaves_avaliadas += 1
        apelido_chave = _identificar(chave, "key_alias", "key_name", "token")
        time = por_time.get(str(chave.get("team_id") or ""))
        if time:
            teto = time
            nivel = "time"
            apelido_teto = _identificar(time, "team_alias", "team_id")
        else:
            teto = padrao
            nivel = NIVEL_PLATAFORMA
            apelido_teto = "plataforma"

        for campo in CAMPOS_DE_TETO:
            valor_chave = _numero(chave.get(campo))
            if valor_chave is None:
                # Chave sem limite herda o de cima; nada a comparar.
                continue
            if valor_chave == 0:
                # Zero é o achado mais grave que há: nada passa por esta chave.
                relatorio.achados.append(
                    Achado(apelido_chave, apelido_teto, campo, valor_chave, valor_chave,
                           NIVEL_CHAVE, SEVERIDADE_INCOERENTE)
                )
                continue
            valor_teto = _numero(teto.get(campo))
            if valor_teto is None:
                relatorio.achados.append(
                    Achado(apelido_chave, apelido_teto, campo, valor_chave, None, nivel,
                           SEVERIDADE_SEM_TETO)
                )
                continue
            if valor_chave > valor_teto:
                relatorio.achados.append(
                    Achado(apelido_chave, apelido_teto, campo, valor_chave, valor_teto,
                           nivel, SEVERIDADE_INCOERENTE)
                )

    # Um time também não pode exceder o padrão da plataforma.
    for time in times:
        apelido_time = _identificar(time, "team_alias", "team_id")
        for campo in CAMPOS_DE_TETO:
            valor_time = _numero(time.get(campo))
            if valor_time == 0:
                relatorio.achados.append(
                    Achado(apelido_time, apelido_time, campo, valor_time, valor_time,
                           NIVEL_TIME, SEVERIDADE_INCOERENTE)
                )
                continue
            valor_padrao = _numero(padrao.get(campo))
            if valor_time is None or valor_padrao is None:
                continue
            if valor_time > valor_padrao:
                relatorio.achados.append(
                    Achado(apelido_time, "plataforma", campo, valor_time, valor_padrao,
                           NIVEL_PLATAFORMA, SEVERIDADE_INCOERENTE, sujeito=NIVEL_TIME)
                )

    return relatorio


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

PREFIXOS_DE_ERRO = {"FALHA", "ERRO", "ERROR", "FAILURE"}
PREFIXOS_DE_AVISO = {"AVISO", "WARN", "WARNING"}

# Quanto do erro do gateway cabe na tela. O `/health` devolve o traceback
# inteiro do proxy junto com a mensagem do provedor; a primeira linha é a que
# diz o que aconteceu, o resto é ruído para quem opera.
LIMITE_DO_DETALHE = 160


def _classificar_erro_do_gateway(erro: Any) -> Dict[str, str]:
    """Traduz o erro que o `/health` do gateway devolve para um estado da tela.

    Conservador de propósito: só chama de RECUSADA o que o provedor disse ser
    problema de autenticação. Qualquer outra falha vira "desconhecido", porque
    marcar de inválida uma chave boa manda o operador trocar a credencial errada.
    """
    texto = str(erro or "").strip()

    # SÓ o cabeçalho entra na classificação. O `/health` cola o traceback do
    # proxy depois da mensagem, e um traceback tem números de linha: uma falha
    # qualquer cujo rastro passe por `File "...", line 401` viraria "chave
    # recusada" na tela, e o operador iria trocar uma credencial que estava boa.
    cabecalho = re.split(r"stack trace|traceback \(most recent call last\)", texto,
                         maxsplit=1, flags=re.IGNORECASE)[0]
    minusculo = cabecalho.lower()
    # One line: a provider answers with JSON spread over several.
    primeira_linha = " ".join(cabecalho.split())[:LIMITE_DO_DETALHE] or Message("engine.no_detail")

    if ("authenticationerror" in minusculo
            or "invalid api key" in minusculo
            or "invalid_api_key" in minusculo
            or "api key not valid" in minusculo
            or "unauthorized" in minusculo):
        return {"state": STATE_INVALID, "detail": primeira_linha}
    limitado = {"state": STATE_RATE_LIMITED,
                "detail": Message("engine.gateway_rate_limited", detail=primeira_linha)}
    if "ratelimiterror" in minusculo or "rate limit" in minusculo:
        return limitado
    if ("apiconnectionerror" in minusculo or "connection" in minusculo
            or "timeout" in minusculo or "timed out" in minusculo):
        return {"state": STATE_UNREACHABLE,
                "detail": Message("engine.gateway_unreachable", detail=primeira_linha)}
    # A bare status code comes last, as a whole number: a port, an address or an
    # object id can hold the same digits.
    if re.search(r"\b401\b", minusculo):
        return {"state": STATE_INVALID, "detail": primeira_linha}
    if re.search(r"\b429\b", minusculo):
        return limitado
    return {"state": "unknown",
            "detail": Message("engine.gateway_unexplained", detail=primeira_linha)}


def log_msg(prefixo: str, texto: str):
    """Nível segue o prefixo: com LOG_LEVEL=WARNING a falha continua aparecendo."""
    logger = get_logger()
    alvo = str(prefixo).upper()
    # The logger writes the level itself: a tag that repeats it says nothing.
    mensagem = texto if alvo in ("INFO", "ERROR", "WARNING") else f"[{prefixo}] {texto}"
    if alvo in PREFIXOS_DE_ERRO:
        logger.error(mensagem)
    elif alvo in PREFIXOS_DE_AVISO:
        logger.warning(mensagem)
    else:
        logger.info(mensagem)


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
                with prazo_de_leitura(max(PRAZO_MINIMO_DO_CICLO, self.settings.sync_interval)):
                    return self._sync_all_locked()
            except Exception as e:
                # Fronteira do ciclo. Payload malformado ou tipo inesperado é um
                # ciclo que falhou, e não a morte de quem o conduz: o agendador,
                # o laço do daemon e o botão da tela chamam todos por aqui.
                detalhe = " ".join(str(e).split())[:LIMITE_DO_DETALHE]
                erro = Message("engine.unexpected_error", type=type(e).__name__, detail=detalhe)
                log_msg("FALHA", f"Ciclo interrompido por {erro}")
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
                    "errors": [Message("engine.cycle", error=erro)],
                }

    def _sync_all_locked(self) -> Dict[str, Any]:
        agora = datetime.now(timezone.utc).isoformat()
        resumo: Dict[str, Any] = {
            "timestamp": agora,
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
        chaves_brutas = self._ler(Message("engine.read_keys"), self.client.list_keys, resumo,
                                  ("keys", "expiring", "limit_findings"))
        times = self._ler(Message("engine.read_teams"), self.client.list_teams, resumo,
                          ("teams", "limit_findings"))
        modelos_brutos = self._ler(Message("engine.read_models"), self.client.list_models, resumo,
                                   ("models", "invalid_credentials"))

        if chaves_brutas is None and times is None and modelos_brutos is None:
            # Nada respondeu: o proxy está fora, e não há o que relatar.
            resumo["success"] = False
            return resumo

        chaves_brutas = chaves_brutas or []
        times = times or []
        modelos_brutos = modelos_brutos or []

        chaves = [VirtualKeyRecord(k) for k in chaves_brutas]
        modelos = [RegisteredModelRecord(m) for m in modelos_brutos]
        resumo["keys"] = len(chaves)
        resumo["teams"] = len(times)
        resumo["models"] = len(modelos)
        if "keys" not in resumo["unknown"]:
            # A count per state of keys nobody listed would be zeros that mean unknown.
            resumo["summary"] = summarize(chaves, self.settings.refresh_margin)

        log_msg("INFO", f"Inspecionando {len(chaves)} chave(s), {len(times)} time(s) e "
                        f"{len(modelos)} modelo(s) em {self.settings.litellm_url}")

        # 1. Chaves virtuais perto do fim ou já vencidas.
        for chave in chaves:
            estado = chave.health_status(self.settings.refresh_margin)
            detalhe = {"kind": "key", "name": chave.alias, "status": estado, "actions": []}
            if estado in ("expiring_soon", "expired", "blocked", "over_budget"):
                if estado in ("expiring_soon", "expired"):
                    resumo["expiring"] += 1
                nota = {
                    "expiring_soon": Message("engine.expiring_soon"),
                    "expired": Message("engine.expired"),
                    "blocked": Message("engine.blocked"),
                    "over_budget": Message("engine.over_budget"),
                }[estado]
                if estado == "blocked" and not chave.blocked:
                    # O estado veio de limite zero (rpm, tpm ou paralelismo), e
                    # não do campo `blocked`: quem for procurar a chave bloqueada
                    # na tela do proxy não a encontra.
                    nota = Message("engine.zero_limit")
                detalhe["actions"].append(nota)
                log_msg("AVISO" if estado != "expired" else "FALHA",
                        f"[chave · {chave.alias}] {nota}")
            resumo["details"].append(detalhe)

        # 2. Chaves de provedor declaradas nos modelos.
        if self.settings.validate_credentials:
            self._verificar_modelos(modelos, resumo)

        # 3. Coerencia dos limites.
        relatorio = avaliar(chaves_brutas, times, self.settings.platform_caps())
        for achado in relatorio.por_severidade(SEVERIDADE_INCOERENTE):
            resumo["limit_findings"] += 1
            log_msg("AVISO", f"[limite] {achado.mensagem}")
            resumo["details"].append(
                {"kind": "limit", "name": achado.key_alias, "status": achado.severidade,
                 "actions": [achado.mensagem]}
            )

        if resumo["errors"]:
            resumo["success"] = False
        return resumo

    def _ler(self, rotulo: str, funcao, resumo: Dict[str, Any], feeds: Tuple[str, ...]):
        """Executa uma leitura, registrando a falha em vez de propagá-la."""
        try:
            return funcao()
        except GatewayError as e:
            log_msg("FALHA", f"Não foi possível ler {rotulo}: {e}")
            resumo["errors"].append(Joined([rotulo, e.args[0]]))
            resumo["unknown"].extend(name for name in feeds if name not in resumo["unknown"])
            return None

    def _veredito_do_gateway(
        self, modelos: List[RegisteredModelRecord]
    ) -> Optional[Dict[str, Dict[str, str]]]:
        """Pergunta ao proxy o que ELE acha de cada modelo, por `model_id`.

        Existe porque a pergunta não tem resposta deste lado: o `/model/info`
        remove `api_key` da resposta, então o cadastro nunca traz o segredo nem
        a referência de ambiente. Quem consegue testar a chave é quem a tem — o
        proxy. Esta função traduz o `/health` dele para o mesmo vocabulário de
        estados que a sonda local usa, para que a tela não precise saber de onde
        veio o veredito.
        """
        if not modelos:
            return {}
        # Uma requisição só, mas ela fala com N provedores: o timeout da leitura
        # de cadastro não serve aqui, e estourar transformaria um ciclo inteiro
        # em erro por causa de um provedor lento.
        limite = max(30.0, self.settings.validation_timeout * len(modelos))
        try:
            saude = self.client.health_check(timeout=limite)
        except GatewayError as e:
            log_msg("AVISO", f"Não foi possível obter o veredito do gateway: {e}")
            return None
        if "healthy_endpoints" not in saude and "unhealthy_endpoints" not in saude:
            # No /health route, or an answer in another format: nobody was judged.
            return None

        vereditos: Dict[str, Dict[str, str]] = {}
        for item in saude.get("healthy_endpoints") or []:
            if isinstance(item, dict) and item.get("model_id"):
                vereditos[str(item["model_id"])] = {
                    "state": STATE_VALID,
                    "detail": Message("engine.accepted_by_gateway"),
                }
        for item in saude.get("unhealthy_endpoints") or []:
            if not isinstance(item, dict) or not item.get("model_id"):
                continue
            vereditos[str(item["model_id"])] = _classificar_erro_do_gateway(item.get("error"))
        return vereditos

    def _verificar_modelos(self, modelos: List[RegisteredModelRecord], resumo: Dict[str, Any]) -> None:
        # Só vale a pena perguntar ao gateway se houver modelo cujo segredo este
        # lado não enxerga — que, com o gateway atual, é todo modelo.
        invisiveis = [m for m in modelos if m.key_is_env_reference or not m.api_key]
        vereditos = self._veredito_do_gateway(invisiveis) if invisiveis else {}
        if vereditos is None:
            # How many keys the providers refuse is unknown, which is not zero.
            resumo.setdefault("unknown", []).append("invalid_credentials")
            vereditos = {}

        for modelo in modelos:
            # Deployments can share a name: the id is what tells them apart.
            detalhe = {"kind": "model", "name": modelo.name, "model_id": modelo.model_id,
                       "status": "unknown", "actions": []}
            if modelo.key_is_env_reference or not modelo.api_key:
                veredito = vereditos.get(modelo.model_id)
                if not veredito:
                    # Sem veredito de ninguém: a chave não está no cadastro e o
                    # gateway não respondeu por este modelo. Dizer "inválida"
                    # seria inventar; "não verificada" é o que de fato houve.
                    detalhe["status"] = "not_checked"
                    detalhe["actions"].append(Message("engine.no_verdict"))
                    resumo["details"].append(detalhe)
                    continue
                detalhe["status"] = veredito["state"]
                if veredito["state"] == STATE_INVALID:
                    resumo["invalid_credentials"] += 1
                    nota = Message("engine.key_refused", detail=veredito["detail"])
                    detalhe["actions"].append(nota)
                    log_msg("FALHA", f"[modelo · {modelo.name}] {nota}")
                else:
                    detalhe["actions"].append(veredito["detail"])
                resumo["details"].append(detalhe)
                continue

            resta = resta_do_prazo()
            if resta is not None and resta <= 0:
                detalhe["status"] = "not_checked"
                detalhe["actions"].append(PRAZO_ESGOTADO)
                resumo["details"].append(detalhe)
                continue
            resultado = check_api_key(
                modelo.provider,
                modelo.api_key,
                base_url=modelo.api_base,
                timeout=self.settings.validation_timeout if resta is None
                else min(self.settings.validation_timeout, resta),
            )
            detalhe["status"] = resultado.state
            if resultado.state == STATE_INVALID:
                resumo["invalid_credentials"] += 1
                nota = Message("engine.key_refused", detail=resultado.detail)
                detalhe["actions"].append(nota)
                log_msg("FALHA", f"[modelo · {modelo.name}] {nota}")
            elif resultado.state == STATE_RATE_LIMITED:
                detalhe["actions"].append(Message("engine.probe_rate_limited", detail=resultado.detail))
            elif resultado.state == STATE_UNREACHABLE:
                detalhe["actions"].append(Message("engine.probe_unreachable", detail=resultado.detail))
            else:
                detalhe["actions"].append(Message("engine.probe_accepted", detail=resultado.detail))
            resumo["details"].append(detalhe)


# ---------------------------------------------------------------------------
# Combos de resiliência, na forma deste gateway
# ---------------------------------------------------------------------------

# Os três tipos de fallback do roteador do gateway, na ordem em que a tela os
# mostra. O valor é a CHAVE de tradução do rótulo; `general` não tem rótulo
# porque é o caso comum e nomear o óbvio só ocupa a linha.
TIPOS_DE_FALLBACK = (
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
    for campo, tipo, rotulo in TIPOS_DE_FALLBACK:
        entradas = router_settings.get(campo)
        if isinstance(entradas, dict):
            entradas = [entradas]
        if not isinstance(entradas, list):
            continue
        for entrada in entradas:
            if not isinstance(entrada, dict):
                continue
            for principal, reservas in entrada.items():
                if isinstance(reservas, str):
                    reservas = [reservas]
                if not isinstance(reservas, list):
                    continue
                combos.append({
                    "name": str(principal),
                    "models": [str(m) for m in reservas],
                    "kind": tipo,
                    "kindLabelKey": rotulo,
                })
    return combos
