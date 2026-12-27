"""Freio contra força bruta e varredura automatizada, sem depender de ninguém.

Um painel preso ao loopback não precisa disso. Um painel atrás de um túnel
precisa, e o túnel é um botão que o operador aperta quando quiser — então o
freio tem de já estar aqui quando ele apertar.

Três camadas, da mais barata para a mais cara:

1. **Teto por janela.** Mais de `TENTATIVAS_POR_JANELA` tentativas de login no
   mesmo endereço dentro de `JANELA_EM_SEGUNDOS` devolve **429** com
   `Retry-After`. É o que para o script que tenta mil senhas por minuto.

2. **Espera que cresce.** Cada falha seguida atrasa a resposta seguinte, dobrando
   até um teto. Um humano que errou a senha espera meio segundo; um robô que erra
   sempre passa a esperar mais. O atraso é do lado do servidor: não há nada no
   cliente para desligar.

3. **Desafio interativo direto.** Depois de `FALHAS_ATE_DESAFIO` falhas, o formulário
   só é aceito com a seleção do item solicitado entre opções visuais. Instantâneo
   para humanos (1 clique, zero travamento de CPU ou spinner), e barra scripts e
   robôs que tentam ataques automatizados em massa. O desafio viaja assinado na
   própria tela: o servidor só guarda o que já foi respondido.

O estado vive em memória, por processo. Reiniciar zera os contadores, o que é
aceitável: reiniciar é justamente o que um atacante não consegue fazer.
"""

import base64
import hashlib
import hmac
import secrets
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple

JANELA_EM_SEGUNDOS = 300
TENTATIVAS_POR_JANELA = 10

FALHAS_ATE_DESAFIO = 3
ESPERA_INICIAL_EM_SEGUNDOS = 0.5
ESPERA_MAXIMA_EM_SEGUNDOS = 5.0

# Quantidade padrão e máxima de opções exibidas no desafio interativo.
DIFICULDADE = 4
DIFICULDADE_MAXIMA = 6
# Desafios já respondidos, lembrados até vencerem: é o que os faz de uso único.
DESAFIOS_RESPONDIDOS_GUARDADOS = 10_000

# Catálogo de itens do desafio interativo (identificador, ícone do Bootstrap Icons)
ITENS_DESAFIO: Tuple[Tuple[str, str], ...] = (
    ("key", "bi-key-fill"),
    ("shield", "bi-shield-fill"),
    ("lock", "bi-lock-fill"),
    ("star", "bi-star-fill"),
    ("heart", "bi-heart-fill"),
    ("bell", "bi-bell-fill"),
    ("lightning", "bi-lightning-fill"),
    ("gear", "bi-gear-fill"),
    ("sun", "bi-sun-fill"),
    ("moon", "bi-moon-stars-fill"),
    ("cloud", "bi-cloud-fill"),
    ("fire", "bi-fire"),
    ("droplet", "bi-droplet-fill"),
    ("tree", "bi-tree-fill"),
    ("flower", "bi-flower1"),
    ("gem", "bi-gem"),
    ("trophy", "bi-trophy-fill"),
    ("award", "bi-award-fill"),
    ("gift", "bi-gift-fill"),
    ("compass", "bi-compass-fill"),
    ("flag", "bi-flag-fill"),
    ("globe", "bi-globe"),
    ("camera", "bi-camera-fill"),
    ("cup", "bi-cup-hot-fill"),
    ("palette", "bi-palette-fill"),
    ("umbrella", "bi-umbrella-fill"),
    ("rocket", "bi-rocket-takeoff-fill"),
    ("airplane", "bi-airplane-fill"),
    ("bicycle", "bi-bicycle"),
    ("truck", "bi-truck"),
    ("cpu", "bi-cpu-fill"),
    ("terminal", "bi-terminal-fill"),
    ("laptop", "bi-laptop"),
    ("phone", "bi-phone-fill"),
    ("watch", "bi-watch"),
    ("wifi", "bi-wifi"),
)
MAPA_ICONES: Dict[str, str] = dict(ITENS_DESAFIO)


def icone_do_item(item: str) -> str:
    """Ícone Bootstrap correspondente ao item do desafio."""
    return MAPA_ICONES.get(item, "bi-question-circle")


def dificuldade_para(endereco: str) -> int:
    """Quantas opções exigir deste endereço, dado o histórico dele."""
    with _trava:
        falhas = _falhas.get(endereco, 0)
    extra = max(0, (falhas - FALHAS_ATE_DESAFIO) // 3)
    return min(DIFICULDADE + extra, DIFICULDADE_MAXIMA)


_trava = threading.Lock()
_tentativas: Dict[str, List[float]] = {}
_falhas: Dict[str, int] = {}
_respondidos: Dict[str, int] = {}
# Addresses whose shut window already has its log line.
_warned_of_ceiling: Set[str] = set()
_SEGREDO_DOS_DESAFIOS = secrets.token_bytes(32)


def _limpa(agora: float) -> None:
    """Descarta o que saiu da janela, para a memória não crescer sem limite."""
    for endereco in list(_tentativas):
        recentes = [t for t in _tentativas[endereco] if agora - t < JANELA_EM_SEGUNDOS]
        if recentes:
            _tentativas[endereco] = recentes
        else:
            _tentativas.pop(endereco, None)
            _falhas.pop(endereco, None)
            _warned_of_ceiling.discard(endereco)
    for identificador, expira in list(_respondidos.items()):
        if expira < agora:
            _respondidos.pop(identificador, None)


def chave_do_basic(endereco: str) -> str:
    """A porta Basic conta à parte, na janela e nas falhas.

    Um script com a senha velha não tranca o formulário de quem usa o mesmo
    endereço, e quem erra no formulário não derruba o monitoramento.
    """
    return f"basic {endereco}"


def chave_do_sso(endereco: str) -> str:
    """Single sign-on counts apart too: its routes are public and reachable from other sites,

    and filling them must not shut the password form.
    """
    return f"sso {endereco}"


def registra_tentativa(endereco: str, agora: Optional[float] = None) -> Tuple[bool, int]:
    """Anota uma tentativa. Devolve (pode_seguir, segundos_para_tentar_de_novo).

    A refused attempt is not recorded: a flood would otherwise grow the memory and the
    cost of every request, and keep the window shut for as long as it lasted.
    """
    agora = agora if agora is not None else time.time()
    with _trava:
        _limpa(agora)
        marcas = _tentativas.setdefault(endereco, [])
        if len(marcas) >= TENTATIVAS_POR_JANELA:
            espera = int(JANELA_EM_SEGUNDOS - (agora - marcas[0])) + 1
            return False, max(espera, 1)
        marcas.append(agora)
        _warned_of_ceiling.discard(endereco)
        return True, 0


def janela_esgotada(endereco: str, agora: Optional[float] = None) -> Tuple[bool, int]:
    """O endereço já gastou as tentativas da janela? Pergunta sem anotar outra.

    É a pergunta da porta Basic. Lá todo pedido traz a credencial, então só a
    falha é anotada (com `registra_tentativa`): contar também os acertos faria
    o monitoramento que acerta sempre gastar a janela sozinho. Devolve
    (esgotada, segundos_para_tentar_de_novo).
    """
    agora = agora if agora is not None else time.time()
    with _trava:
        _limpa(agora)
        marcas = _tentativas.get(endereco) or []
        if len(marcas) >= TENTATIVAS_POR_JANELA:
            espera = int(JANELA_EM_SEGUNDOS - (agora - marcas[0])) + 1
            return True, max(espera, 1)
        return False, 0


def acabou_de_passar_do_teto(endereco: str) -> bool:
    """Verdadeiro só na primeira recusa da janela: uma linha de log, não uma por pedido."""
    with _trava:
        if endereco in _warned_of_ceiling or len(_tentativas.get(endereco) or ()) < TENTATIVAS_POR_JANELA:
            return False
        _warned_of_ceiling.add(endereco)
        return True


# A porta Basic pergunta (`janela_esgotada`), confere a senha e só depois anota
# a falha. Em paralelo, todos os pedidos passavam pela pergunta antes de a
# primeira falha ser anotada, e o teto virava o número de conexões que o cliente
# abrisse de uma vez. Quem confere segura esta trava da pergunta à anotação.
CONFERENCIA_EM_FILA = threading.Lock()


def espera_por_falhas(endereco: str) -> float:
    """Quanto o servidor segura a resposta, dado o histórico de falhas."""
    with _trava:
        falhas = _falhas.get(endereco, 0)
    if falhas <= 0:
        return 0.0
    return min(ESPERA_INICIAL_EM_SEGUNDOS * (2 ** (falhas - 1)), ESPERA_MAXIMA_EM_SEGUNDOS)


def anota_falha(endereco: str) -> int:
    with _trava:
        _falhas[endereco] = _falhas.get(endereco, 0) + 1
        return _falhas[endereco]


def limpa_apos_sucesso(endereco: str) -> None:
    """Quem acertou a senha deixa de ser suspeito."""
    with _trava:
        _falhas.pop(endereco, None)
        _tentativas.pop(endereco, None)
        _warned_of_ceiling.discard(endereco)


def precisa_de_desafio(endereco: str) -> bool:
    with _trava:
        return _falhas.get(endereco, 0) >= FALHAS_ATE_DESAFIO


def _assina_desafio(carga: str) -> str:
    return hmac.new(_SEGREDO_DOS_DESAFIOS, carga.encode("utf-8"), hashlib.sha256).hexdigest()


def _abre_desafio(desafio: str, agora: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """O conteúdo de um desafio que saiu daqui e ainda vale; None para o resto."""
    codificada, _, assinatura = str(desafio or "").partition(".")
    try:
        carga = base64.urlsafe_b64decode(codificada.encode("ascii")).decode("utf-8")
    except ValueError:
        return None
    # Em bytes: o que vem do formulário pode não ser ASCII, e `compare_digest` levantaria.
    if not hmac.compare_digest(
        assinatura.encode("utf-8", "surrogatepass"), _assina_desafio(carga).encode("ascii")
    ):
        return None
    identificador, expira, alvo, opcoes = carga.split("|")
    if int(expira) < (agora if agora is not None else time.time()):
        return None
    return {"id": identificador, "expira": int(expira), "alvo": alvo, "opcoes": opcoes.split(",")}


def novo_desafio(quantidade: Optional[int] = None) -> str:
    """Cria um desafio interativo, válido pela mesma janela do teto.

    Tudo vai assinado no próprio valor: emitir não guarda nada, então quem pede a
    tela sem parar não derruba o desafio de quem está digitando a senha.
    """
    qtd = DIFICULDADE if quantidade is None else max(3, min(quantidade, len(ITENS_DESAFIO)))
    escolhidos = secrets.SystemRandom().sample(ITENS_DESAFIO, qtd)
    alvo = secrets.choice(escolhidos)[0]
    carga = "|".join((
        secrets.token_hex(16),
        str(int(time.time()) + JANELA_EM_SEGUNDOS),
        alvo,
        ",".join(item[0] for item in escolhidos),
    ))
    codificada = base64.urlsafe_b64encode(carga.encode("utf-8")).decode("ascii")
    return f"{codificada}.{_assina_desafio(carga)}"


def detalhes_do_desafio(desafio: str) -> Optional[Dict[str, Any]]:
    """Devolve as opções e o item alvo do desafio, sem consumi-lo."""
    info = _abre_desafio(desafio)
    if info is None:
        return None
    with _trava:
        if info["id"] in _respondidos:
            return None
    return {"id": desafio, "alvo": info["alvo"], "opcoes": info["opcoes"]}


def resposta_confere(desafio: str, resposta: str, dificuldade: Optional[int] = None) -> bool:
    """Confere a resposta do desafio e o consome (uso único)."""
    if not desafio or not resposta:
        return False
    info = _abre_desafio(desafio)
    if info is None:
        return False
    with _trava:
        if info["id"] in _respondidos:
            return False
        if len(_respondidos) >= DESAFIOS_RESPONDIDOS_GUARDADOS:
            _respondidos.pop(next(iter(_respondidos)), None)
        _respondidos[info["id"]] = info["expira"]
    return str(resposta).strip().lower() == info["alvo"]


def endereco_do_cliente(client_address) -> str:
    """Só o endereço, sem a porta de origem, que muda a cada conexão."""
    try:
        return str(client_address[0])
    except (TypeError, IndexError):
        return "desconhecido"
