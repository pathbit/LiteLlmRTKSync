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

WINDOW_SECONDS = 300
ATTEMPTS_PER_WINDOW = 10

FAILURES_BEFORE_CHALLENGE = 3
INITIAL_DELAY_SECONDS = 0.5
MAX_DELAY_SECONDS = 5.0

# Quantidade padrão e máxima de opções exibidas no desafio interativo.
DIFFICULTY = 4
MAX_DIFFICULTY = 6
# Desafios já respondidos, lembrados até vencerem: é o que os faz de uso único.
STORED_ANSWERED_CHALLENGES = 10_000

# Catálogo de itens do desafio interativo (identificador, ícone do Bootstrap Icons)
CHALLENGE_ITEMS: Tuple[Tuple[str, str], ...] = (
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
ICON_MAP: Dict[str, str] = dict(CHALLENGE_ITEMS)


def item_icon(item: str) -> str:
    """Ícone Bootstrap correspondente ao item do desafio."""
    return ICON_MAP.get(item, "bi-question-circle")


def difficulty_for(address: str) -> int:
    """Quantas opções exigir deste endereço, dado o histórico dele."""
    with _lock:
        failures = _failures.get(address, 0)
    extra = max(0, (failures - FAILURES_BEFORE_CHALLENGE) // 3)
    return min(DIFFICULTY + extra, MAX_DIFFICULTY)


_lock = threading.Lock()
_attempts: Dict[str, List[float]] = {}
_failures: Dict[str, int] = {}
_answered: Dict[str, int] = {}
# Addresses whose shut window already has its log line.
_warned_of_ceiling: Set[str] = set()
_CHALLENGE_SECRET = secrets.token_bytes(32)


def _prune(now: float) -> None:
    """Descarta o que saiu da janela, para a memória não crescer sem limite."""
    for address in list(_attempts):
        recent = [t for t in _attempts[address] if now - t < WINDOW_SECONDS]
        if recent:
            _attempts[address] = recent
        else:
            _attempts.pop(address, None)
            _failures.pop(address, None)
            _warned_of_ceiling.discard(address)
    for identifier, expires in list(_answered.items()):
        if expires < now:
            _answered.pop(identifier, None)


def basic_key(address: str) -> str:
    """A porta Basic conta à parte, na janela e nas falhas.

    Um script com a senha velha não tranca o formulário de quem usa o mesmo
    endereço, e quem erra no formulário não derruba o monitoramento.
    """
    return f"basic {address}"


def sso_key(address: str) -> str:
    """Single sign-on counts apart too: its routes are public and reachable from other sites,

    and filling them must not shut the password form.
    """
    return f"sso {address}"


def register_attempt(address: str, now: Optional[float] = None) -> Tuple[bool, int]:
    """Anota uma tentativa. Devolve (pode_seguir, segundos_para_tentar_de_novo).

    A refused attempt is not recorded: a flood would otherwise grow the memory and the
    cost of every request, and keep the window shut for as long as it lasted.
    """
    now = now if now is not None else time.time()
    with _lock:
        _prune(now)
        marks = _attempts.setdefault(address, [])
        if len(marks) >= ATTEMPTS_PER_WINDOW:
            wait_seconds = int(WINDOW_SECONDS - (now - marks[0])) + 1
            return False, max(wait_seconds, 1)
        marks.append(now)
        _warned_of_ceiling.discard(address)
        return True, 0


def window_exhausted(address: str, now: Optional[float] = None) -> Tuple[bool, int]:
    """O endereço já gastou as tentativas da janela? Pergunta sem anotar outra.

    É a pergunta da porta Basic. Lá todo pedido traz a credencial, então só a
    falha é anotada (com `registra_tentativa`): contar também os acertos faria
    o monitoramento que acerta sempre gastar a janela sozinho. Devolve
    (esgotada, segundos_para_tentar_de_novo).
    """
    now = now if now is not None else time.time()
    with _lock:
        _prune(now)
        marks = _attempts.get(address) or []
        if len(marks) >= ATTEMPTS_PER_WINDOW:
            wait_seconds = int(WINDOW_SECONDS - (now - marks[0])) + 1
            return True, max(wait_seconds, 1)
        return False, 0


def just_went_over_the_cap(address: str) -> bool:
    """Verdadeiro só na primeira recusa da janela: uma linha de log, não uma por pedido."""
    with _lock:
        if address in _warned_of_ceiling or len(_attempts.get(address) or ()) < ATTEMPTS_PER_WINDOW:
            return False
        _warned_of_ceiling.add(address)
        return True


# A porta Basic pergunta (`janela_esgotada`), confere a senha e só depois anota
# a falha. Em paralelo, todos os pedidos passavam pela pergunta antes de a
# primeira falha ser anotada, e o teto virava o número de conexões que o cliente
# abrisse de uma vez. Quem confere segura esta trava da pergunta à anotação.
PASSWORD_CHECK_LOCK = threading.Lock()


def failure_delay(address: str) -> float:
    """Quanto o servidor segura a resposta, dado o histórico de falhas."""
    with _lock:
        failures = _failures.get(address, 0)
    if failures <= 0:
        return 0.0
    return min(INITIAL_DELAY_SECONDS * (2 ** (failures - 1)), MAX_DELAY_SECONDS)


def record_failure(address: str) -> int:
    with _lock:
        _failures[address] = _failures.get(address, 0) + 1
        return _failures[address]


def clear_after_success(address: str) -> None:
    """Quem acertou a senha deixa de ser suspeito."""
    with _lock:
        _failures.pop(address, None)
        _attempts.pop(address, None)
        _warned_of_ceiling.discard(address)


def needs_challenge(address: str) -> bool:
    with _lock:
        return _failures.get(address, 0) >= FAILURES_BEFORE_CHALLENGE


def _sign_challenge(payload: str) -> str:
    return hmac.new(_CHALLENGE_SECRET, payload.encode("utf-8"), hashlib.sha256).hexdigest()


def _open_challenge(challenge: str, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """O conteúdo de um desafio que saiu daqui e ainda vale; None para o resto."""
    encoded, _, signature = str(challenge or "").partition(".")
    try:
        payload = base64.urlsafe_b64decode(encoded.encode("ascii")).decode("utf-8")
    except ValueError:
        return None
    # Em bytes: o que vem do formulário pode não ser ASCII, e `compare_digest` levantaria.
    if not hmac.compare_digest(
        signature.encode("utf-8", "surrogatepass"), _sign_challenge(payload).encode("ascii")
    ):
        return None
    identifier, expires, target, options = payload.split("|")
    if int(expires) < (now if now is not None else time.time()):
        return None
    return {"id": identifier, "expires": int(expires), "target": target, "options": options.split(",")}


def new_challenge(option_count: Optional[int] = None) -> str:
    """Cria um desafio interativo, válido pela mesma janela do teto.

    Tudo vai assinado no próprio valor: emitir não guarda nada, então quem pede a
    tela sem parar não derruba o desafio de quem está digitando a senha.
    """
    count = DIFFICULTY if option_count is None else max(3, min(option_count, len(CHALLENGE_ITEMS)))
    chosen = secrets.SystemRandom().sample(CHALLENGE_ITEMS, count)
    target = secrets.choice(chosen)[0]
    payload = "|".join((
        secrets.token_hex(16),
        str(int(time.time()) + WINDOW_SECONDS),
        target,
        ",".join(item[0] for item in chosen),
    ))
    encoded = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")
    return f"{encoded}.{_sign_challenge(payload)}"


def challenge_details(challenge: str) -> Optional[Dict[str, Any]]:
    """Devolve as opções e o item alvo do desafio, sem consumi-lo."""
    info = _open_challenge(challenge)
    if info is None:
        return None
    with _lock:
        if info["id"] in _answered:
            return None
    return {"id": challenge, "target": info["target"], "options": info["options"]}


def answer_matches(challenge: str, answer: str, difficulty: Optional[int] = None) -> bool:
    """Confere a resposta do desafio e o consome (uso único)."""
    if not challenge or not answer:
        return False
    info = _open_challenge(challenge)
    if info is None:
        return False
    with _lock:
        if info["id"] in _answered:
            return False
        if len(_answered) >= STORED_ANSWERED_CHALLENGES:
            _answered.pop(next(iter(_answered)), None)
        _answered[info["id"]] = info["expires"]
    return str(answer).strip().lower() == info["target"]


def client_ip(client_address) -> str:
    """Só o endereço, sem a porta de origem, que muda a cada conexão."""
    try:
        return str(client_address[0])
    except (TypeError, IndexError):
        return "desconhecido"
