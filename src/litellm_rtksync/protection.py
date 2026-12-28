"""Throttle against brute force and automated scanning, relying on nobody else.

A dashboard held to loopback does not need this. A dashboard behind a tunnel
does, and the tunnel is a button the operator presses whenever they like — so
the throttle has to be here already when they press it.

Three layers, from cheapest to most expensive:

1. **Cap per window.** More than `ATTEMPTS_PER_WINDOW` sign-in attempts from the
   same address within `WINDOW_SECONDS` returns **429** with `Retry-After`. It
   is what stops the script that tries a thousand passwords a minute.

2. **Growing delay.** Each consecutive failure delays the next response, doubling
   up to a cap. A human who mistyped the password waits half a second; a bot
   that always fails ends up waiting longer. The delay is on the server side:
   there is nothing on the client to turn off.

3. **Direct interactive challenge.** After `FAILURES_BEFORE_CHALLENGE` failures,
   the form is only accepted with the requested item picked among visual
   options. Instant for humans (1 click, no CPU freeze or spinner), and it stops
   scripts and bots that try mass automated attacks. The challenge travels
   signed in the screen itself: the server only keeps what was already answered.

The state lives in memory, per process. A restart resets the counters, which is
acceptable: restarting is precisely what an attacker cannot do.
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

# Default and maximum number of options shown in the interactive challenge.
DIFFICULTY = 4
MAX_DIFFICULTY = 6
# Answered challenges, remembered until they expire: this makes them single-use.
STORED_ANSWERED_CHALLENGES = 10_000

# Catalog of interactive challenge items (identifier, Bootstrap Icons icon)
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
    """Bootstrap icon matching the challenge item."""
    return ICON_MAP.get(item, "bi-question-circle")


def difficulty_for(address: str) -> int:
    """How many options to require from this address, given its history."""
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
    """Drops what left the window, so memory does not grow without limit."""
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
    """The Basic door is counted separately, in the window and in the failures.

    A script with the old password does not lock the form for whoever uses the same
    address, and someone failing on the form does not take down monitoring.
    """
    return f"basic {address}"


def sso_key(address: str) -> str:
    """Single sign-on counts apart too: its routes are public and reachable from other sites,

    and filling them must not shut the password form.
    """
    return f"sso {address}"


def register_attempt(address: str, now: Optional[float] = None) -> Tuple[bool, int]:
    """Records an attempt. Returns (may_proceed, seconds_until_retry).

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
    """Has the address used up the window's attempts? Asks without recording one.

    This is the Basic door's question. There every request carries the credential,
    so only the failure is recorded (with `register_attempt`): counting successes
    too would make monitoring that always succeeds use up the window by itself.
    Returns (exhausted, seconds_until_retry).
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
    """True only on the window's first refusal: one log line, not one per request."""
    with _lock:
        if address in _warned_of_ceiling or len(_attempts.get(address) or ()) < ATTEMPTS_PER_WINDOW:
            return False
        _warned_of_ceiling.add(address)
        return True


# The Basic door asks (`window_exhausted`), checks the password and only then
# records the failure. In parallel, every request got past the question before
# the first failure was recorded, and the cap became the number of connections
# the client opened at once. Whoever checks holds this lock from question to
# record.
PASSWORD_CHECK_LOCK = threading.Lock()


def failure_delay(address: str) -> float:
    """How long the server holds the response, given the failure history."""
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
    """Whoever got the password right is no longer a suspect."""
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
    """The content of a challenge that came from here and is still valid; else None."""
    encoded, _, signature = str(challenge or "").partition(".")
    try:
        payload = base64.urlsafe_b64decode(encoded.encode("ascii")).decode("utf-8")
    except ValueError:
        return None
    # In bytes: what comes from the form may not be ASCII, and `compare_digest` would raise.
    if not hmac.compare_digest(
        signature.encode("utf-8", "surrogatepass"), _sign_challenge(payload).encode("ascii")
    ):
        return None
    identifier, expires, target, options = payload.split("|")
    if int(expires) < (now if now is not None else time.time()):
        return None
    return {"id": identifier, "expires": int(expires), "target": target, "options": options.split(",")}


def new_challenge(option_count: Optional[int] = None) -> str:
    """Creates an interactive challenge, valid for the same window as the cap.

    Everything goes signed in the value itself: issuing stores nothing, so someone
    requesting the screen nonstop does not knock out the challenge of whoever is
    typing the password.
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
    """Returns the challenge's options and target item, without consuming it."""
    info = _open_challenge(challenge)
    if info is None:
        return None
    with _lock:
        if info["id"] in _answered:
            return None
    return {"id": challenge, "target": info["target"], "options": info["options"]}


def answer_matches(challenge: str, answer: str, difficulty: Optional[int] = None) -> bool:
    """Checks the challenge answer and consumes it (single use)."""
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
    """Only the address, without the source port, which changes on each connection."""
    try:
        return str(client_address[0])
    except (TypeError, IndexError):
        return "desconhecido"
