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
"""

import base64
import hashlib
import hmac
import secrets
import threading
import time
from typing import NamedTuple, Optional

from .identity import SESSION_COOKIE_NAME, STATE_COOKIE_NAME

# Eight hours: one work shift. After that the operator signs in again.
SESSION_TTL_SECONDS = 8 * 60 * 60

# The SSO state lasts as long as picking the account at the provider, no longer.
STATE_TTL_SECONDS = 600

# Sessions ended by "Sign out", kept until their expiry passes.
CLOSED_SESSIONS_CAP = 10_000

_SECRET = secrets.token_bytes(32)
CREDENTIALS_LOCK = threading.Lock()
_closed_sessions: dict = {}
_closed_sessions_lock = threading.Lock()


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


def set_cookie_header(value: str, secure: bool = False) -> str:
    """Session cookie: out of reach of page scripts and tied to this site.

    No `Secure` by default, for development over loopback HTTP; with `secure=True`,
    adds `; Secure` when served over HTTPS or behind a proxy.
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
    """Signs the state of the outbound trip to the identity provider.

    All three values come from `secrets.token_urlsafe`, which does not produce `|`:
    the separator is safe, and a value containing it would not survive the read.
    """
    expires = int(
        (now if now is not None else time.time()) + STATE_TTL_SECONDS
    )
    payload = f"{state}|{nonce}|{verifier}|{expires}"
    encoded = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")
    return f"{encoded}.{_sign_state(payload)}"


def read_sso_state(value: str, now: Optional[float] = None) -> Optional[dict]:
    """Returns the state if the cookie is intact and not expired, otherwise None."""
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
    """SSO state cookie: `Lax`, short-lived and restricted to the flow's path.

    It can NOT be `SameSite=Strict` like the session one: the return from the
    provider is a navigation coming from another site, and a `Strict` cookie is
    simply not sent on it — the failure would show up as "sign-in does not work",
    with no error on the screen. No `Secure` on loopback, but `; Secure` over HTTPS.
    """
    s = "; Secure" if secure else ""
    return (
        f"{STATE_COOKIE_NAME}={value}; Path=/sso/; HttpOnly; SameSite=Lax; "
        f"Max-Age={STATE_TTL_SECONDS}{s}"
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
