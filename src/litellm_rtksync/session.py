"""Dashboard session: a signed cookie, issued by a sign-in form.

The dashboard started with Basic Auth only, and that costs three things. The
browser opens a dialog of its own, outside the page, which cannot be styled or
translated; there is no sign-out, because the browser resends the credential
until the window is closed; and any tool that drives a browser gets stuck on the
dialog, which is not HTML.

Basic Auth is still accepted — it is what makes `curl` and scripts work without
a session. What changes is that there is now a second door: a form that hands
out a signed cookie.

The secret that signs the cookie is created per process, in memory. Restarting
the service invalidates open sessions, which is the right choice for a dashboard
that reads credentials: no session survives a password change or a recreated
container.

Pending OIDC logins live in the same process for up to ten minutes. The browser
gets a signed random identifier. Only the server holds the PKCE verifier. A
restart, credential change or eviction requires starting sign-in again.
"""

import base64
import hashlib
import hmac
import re
import secrets
import threading
import time
from http.cookies import Morsel
from typing import NamedTuple, Optional

from .i18n import LANGUAGES
from .identity import SESSION_COOKIE_NAME, STATE_COOKIE_NAME

# Eight hours: one work shift. After that the operator signs in again.
SESSION_TTL_SECONDS = 8 * 60 * 60

# The SSO state lasts as long as picking the account at the provider, no longer.
STATE_TTL_SECONDS = 600
PENDING_SSO_LIMIT = 500

# Sessions ended by "Sign out", kept until their expiry passes.
CLOSED_SESSIONS_CAP = 10_000

_SECRET = secrets.token_bytes(32)
CREDENTIALS_LOCK = threading.Lock()
_closed_sessions: dict = {}
_closed_sessions_lock = threading.Lock()
_pending_sso: dict[str, tuple[float, dict[str, str]]] = {}
_pending_sso_lock = threading.Lock()


class Session(NamedTuple):
    """What an intact cookie says about whoever presents it."""

    user: str
    # Opened with the recovery credential: this is the "forgot my password" path.
    recovery: bool
    identifier: str
    expires: int


def invalidate_sessions() -> None:
    """Discards cookies issued before a credential change."""
    global _SECRET
    with _pending_sso_lock:
        _SECRET = secrets.token_bytes(32)
        _pending_sso.clear()
    with _closed_sessions_lock:
        _closed_sessions.clear()


def _sign(payload: str) -> str:
    return hmac.new(
        _SECRET,
        f"session|{SESSION_COOKIE_NAME}|".encode("ascii") + payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _sign_state(payload: str) -> str:
    """Signature of the state cookie, with the SAME secret and a separate domain.

    There is only one secret — two secrets would be two things to rotate and one to
    forget. The prefix is what stops a value signed for one of the two cookies from
    being accepted as the other: without it, a forged SSO state could be presented as
    a session cookie.
    """
    return hmac.new(
        _SECRET, b"sso-state|" + payload.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def _signature_matches(presented: str, expected: str) -> bool:
    """Compares in constant time and in BYTES, without raising on hostile text.

    The comparison must not leak, through the time it takes, how many leading
    characters matched. And it has to be in bytes: the Cookie header is decoded as
    latin-1, and a single byte above 0x7f in the signature would make
    `compare_digest` raise TypeError — an unhandled exception on a public route, with
    content chosen by the visitor.
    """
    return hmac.compare_digest(
        str(presented or "").encode("utf-8", "surrogatepass"),
        expected.encode("ascii"),
    )


def issue_session(user: str, now: Optional[float] = None, recovery: bool = False) -> str:
    """Returns the cookie value for an already authenticated user.

    The payload is `user|id|door|expires`: the id is what "Sign out" ends, and the
    door is signed so nobody can declare themselves in recovery. The last three
    fields come from here, which is why the username may contain `|`.
    """
    expires = int((now if now is not None else time.time()) + SESSION_TTL_SECONDS)
    port = "r" if recovery else "-"
    payload = f"{user}|{secrets.token_hex(16)}|{port}|{expires}"
    encoded = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")
    return f"{encoded}.{_sign(payload)}"


def read_session(value: str, now: Optional[float] = None) -> Optional[Session]:
    """The cookie's session, if intact, not expired and not ended; otherwise None."""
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
    """Returns the user if the cookie is valid, otherwise None."""
    opened = read_session(value, now)
    return opened.user if opened else None


def end_session(value: str, now: Optional[float] = None) -> None:
    """Ends this cookie's session on the server; the others stay open.

    Only a still-valid cookie goes into the list: `POST /logout` is public, and
    without this anyone could fill it.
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
    # List full: dropping all of them beats accepting an ended one again.
    invalidate_sessions()


def _cookie_header(
    name: str, value: str, *, max_age: int, secure: bool,
    path: str = "/", same_site: str = "Lax", http_only: bool = True,
) -> str:
    # Keep base64 padding unquoted for existing readers. Morsel.set expects
    # an already encoded value, so accept only our token and language alphabet.
    if not re.fullmatch(r"[A-Za-z0-9_.=-]+", value):
        raise ValueError("Invalid cookie value")
    cookie = Morsel()
    cookie.set(name, value, value)
    cookie["path"] = path
    cookie["max-age"] = max_age
    cookie["samesite"] = same_site
    if http_only:
        cookie["httponly"] = True
    if secure:
        cookie["secure"] = True
    return cookie.OutputString()


def language_cookie_header(language: str, secure: bool = False) -> str:
    if language not in LANGUAGES:
        raise ValueError("Unsupported language")
    return _cookie_header(
        "rtksync_lang", language, max_age=31536000, secure=secure, http_only=False
    )


def set_cookie_header(value: str, secure: bool = False) -> str:
    """Session cookie: out of reach of page scripts and tied to this site.

    No `Secure` by default, for development over loopback HTTP; with `secure=True`,
    adds `; Secure` when served over HTTPS or behind a proxy.
    """
    return _cookie_header(
        SESSION_COOKIE_NAME, value, max_age=SESSION_TTL_SECONDS,
        secure=secure, same_site="Strict",
    )


def clear_cookie_header(secure: bool = False) -> str:
    s = "; Secure" if secure else ""
    return (
        f"{SESSION_COOKIE_NAME}=; Path=/; Expires=Thu, 01 Jan 1970 00:00:00 GMT; "
        f"Max-Age=0; HttpOnly; SameSite=Strict{s}"
    )


def read_cookie(cookie_header: str, wanted_name: str) -> str:
    """Extracts a cookie by name from a raw Cookie header."""
    for part in (cookie_header or "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == wanted_name:
            return value
    return ""


def session_from_header(cookie_header: str) -> str:
    """Extracts the value of our session cookie from a raw Cookie header."""
    return read_cookie(cookie_header, SESSION_COOKIE_NAME)


# --- SSO state cookie -------------------------------------------------------
#
# It lives here, not in a module of its own, so the signing secret stays ONE per
# process: two secrets would be two surfaces to keep up to date, and the second
# is always the one somebody forgets to rotate.


def issue_sso_state(
    state: str, nonce: str, verifier: str, now: Optional[float] = None
) -> str:
    """Return a signed random identifier for one pending OIDC login."""
    identifier = secrets.token_hex(32)
    with _pending_sso_lock:
        instant = time.time() if now is None else now
        for key, (expires, _) in list(_pending_sso.items()):
            if expires <= instant:
                del _pending_sso[key]
        if len(_pending_sso) >= PENDING_SSO_LIMIT:
            # Public sign-in starts can fill the store. Evict the oldest pending login.
            del _pending_sso[next(iter(_pending_sso))]
        _pending_sso[identifier] = (
            instant + STATE_TTL_SECONDS,
            {"state": state, "nonce": nonce, "verifier": verifier},
        )
        return f"{identifier}.{_sign_state(identifier)}"


def read_sso_state(value: str, now: Optional[float] = None) -> Optional[dict]:
    """Authenticate and consume a pending login atomically, including failed callbacks."""
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}\.[0-9a-f]{64}", value):
        return None
    identifier, signature = value.split(".")
    with _pending_sso_lock:
        if not _signature_matches(signature, _sign_state(identifier)):
            return None
        pending = _pending_sso.pop(identifier, None)
        if pending is None:
            return None
        expires, flow = pending
        if expires <= (time.time() if now is None else now):
            return None
        if not all(flow.values()):
            return None
        return flow


def set_state_cookie_header(value: str, secure: bool = False) -> str:
    """SSO state cookie: `Lax`, short-lived and restricted to the flow's path.

    It can NOT be `SameSite=Strict` like the session one: the return from the
    provider is a navigation coming from another site, and a `Strict` cookie is
    simply not sent on it — the failure would show up as "sign-in does not work",
    with no error on the screen. No `Secure` on loopback, but `; Secure` over HTTPS.
    """
    return _cookie_header(
        STATE_COOKIE_NAME, value, max_age=STATE_TTL_SECONDS,
        secure=secure, path="/sso/",
    )


def clear_state_cookie_header(secure: bool = False) -> str:
    """Single-use consumption: same `Path` as the cookie, or the browser keeps it."""
    s = "; Secure" if secure else ""
    return (
        f"{STATE_COOKIE_NAME}=; Path=/sso/; Expires=Thu, 01 Jan 1970 00:00:00 GMT; "
        f"Max-Age=0; HttpOnly; SameSite=Lax{s}"
    )


def state_from_header(cookie_header: str) -> str:
    return read_cookie(cookie_header, STATE_COOKIE_NAME)
