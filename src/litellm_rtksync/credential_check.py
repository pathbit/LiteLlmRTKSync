"""Live validation of the credentials stored in the gateway.

Until now a connection was reported healthy just for carrying an API key -- the
dashboard painted every row green without ever asking the provider whether the key
still worked. This module actually calls each provider and reports what came
back.

What counts as a valid credential: the provider accepted the authentication.
A 404 for a missing model or a 400 for an empty body still means the key was
accepted, so only 401/403 (and the idiomatic 400 that Google AI Studio returns
for a bad key) are treated as a rejection.

Endpoint choices are deliberate, and were measured rather than assumed:

- OpenRouter's ``/api/v1/models`` answers 200 with no credential at all, so it
  cannot validate anything. ``/api/v1/key`` answers 401.
- Ollama Cloud's catalog is public for the same reason; a chat completion is
  the cheapest call that requires the key.
- Google AI Studio authenticates with the ``x-goog-api-key`` header and answers
  400 -- not 401 -- for a bad key.
- OAuth access tokens are checked with Google's ``tokeninfo``, which answers 400
  once the token dies.
"""

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Callable, Dict, Optional

from .identity import PRODUCT_NAME

DEFAULT_TIMEOUT_SECONDS = 8.0
USER_AGENT = f"{PRODUCT_NAME}-CredentialCheck/1.0"

# States a probe can conclude. "not_checked" is the absence of a probe.
STATE_VALID = "valid"
STATE_INVALID = "invalid"
STATE_RATE_LIMITED = "rate_limited"
STATE_UNREACHABLE = "unreachable"
STATE_UNSUPPORTED = "unsupported"


@dataclass
class CheckResult:
    """Outcome of a single credential probe."""

    state: str
    detail: str = ""
    http_status: int = 0
    latency_ms: int = 0
    checked_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "credentialState": self.state,
            "credentialDetail": self.detail,
            "credentialHttpStatus": self.http_status,
            "credentialLatencyMs": self.latency_ms,
            "credentialCheckedAt": self.checked_at,
        }


@dataclass
class ProbeSpec:
    """How to ask one provider whether a credential is still accepted."""

    url: str
    auth_header: str = "Authorization"
    auth_template: str = "Bearer {key}"
    method: str = "GET"
    body: Optional[bytes] = None
    content_type: str = ""
    # Statuses that mean "credential rejected" beyond the usual 401/403.
    invalid_statuses: tuple = ()


# Matched by substring against the provider name, longest marker first so
# "openai-compatible-chat-ollama-local" never matches the bare "ollama" entry.
API_KEY_PROBES: Dict[str, ProbeSpec] = {
    "groq": ProbeSpec("https://api.groq.com/openai/v1/models"),
    "mistral": ProbeSpec("https://api.mistral.ai/v1/models"),
    "openai": ProbeSpec("https://api.openai.com/v1/models"),
    "anthropic": ProbeSpec(
        "https://api.anthropic.com/v1/models",
        auth_header="x-api-key",
        auth_template="{key}",
    ),
    "openrouter": ProbeSpec("https://openrouter.ai/api/v1/key"),
    # Both answer the model list without a key and refuse a wrong one.
    "opencode-go": ProbeSpec("https://opencode.ai/inference/go/openai/v1/models"),
    "opencode-zen": ProbeSpec("https://opencode.ai/zen/v1/models"),
    "gemini": ProbeSpec(
        "https://generativelanguage.googleapis.com/v1beta/models",
        auth_header="x-goog-api-key",
        auth_template="{key}",
        invalid_statuses=(400,),
    ),
    "ollama": ProbeSpec(
        "https://ollama.com/v1/chat/completions",
        method="POST",
        body=json.dumps({"model": "gpt-oss:20b", "messages": [], "max_tokens": 1}).encode(),
        content_type="application/json",
    ),
}

GOOGLE_TOKENINFO = "https://oauth2.googleapis.com/tokeninfo"



def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _classify(status: int, spec_invalid: tuple = ()) -> str:
    if status in (401, 403) or status in spec_invalid:
        return STATE_INVALID
    if status == 429:
        return STATE_RATE_LIMITED
    # A redirect that was not followed: nobody judged the credential, so it is
    # unproven, never "valid".
    if 300 <= status < 400:
        return STATE_UNREACHABLE
    # A 5xx proves nothing about the credential: it is the provider that has a
    # problem. Treating it as valid stamped "active" on a key that was never
    # checked.
    if status >= 500:
        return STATE_UNREACHABLE
    return STATE_VALID


REDIRECTED_DETAIL = "Redirected: the credential is not sent to another address"
LINE_BREAK_DETAIL = "The stored key holds a line break: it was not sent"


def _answered_elsewhere(request: urllib.request.Request, response: Any) -> bool:
    """Whether the answer came from a request other than the one that carried the credential.

    ``urlopen`` follows a 3xx. The credential does not travel with it (it goes
    in an unredirected header), so what comes back after a redirect says nothing
    about the credential. That includes a chain that returns to the address
    asked: the second request to it went without the credential too. ``urllib``
    leaves ``redirect_dict`` on the request it was given once it follows a 3xx.
    """
    if getattr(request, "redirect_dict", None):
        return True
    try:
        final = response.geturl()
    except Exception:
        return False
    return isinstance(final, str) and bool(final) and final != request.full_url


def close_http_error(response: urllib.error.HTTPError) -> None:
    """Release the socket of an answer that arrived as an exception."""
    try:
        response.close()
    except Exception:
        # A close failure must not mask the original HTTP error.
        pass


def _execute(
    request: urllib.request.Request,
    timeout: float,
    opener: Optional[Callable] = None,
    spec_invalid: tuple = (),
) -> CheckResult:
    """Run one probe and turn whatever happened into a CheckResult."""
    send = opener or urllib.request.urlopen
    started = time.time()
    try:
        with send(request, timeout=timeout) as resp:
            status = getattr(resp, "status", 200)
            elsewhere = _answered_elsewhere(request, resp)
            return CheckResult(
                state=STATE_UNREACHABLE if elsewhere else _classify(status, spec_invalid),
                detail=REDIRECTED_DETAIL if elsewhere else f"HTTP {status}",
                http_status=status,
                latency_ms=int((time.time() - started) * 1000),
                checked_at=_now_iso(),
            )
    except urllib.error.HTTPError as e:
        # The provider answered -- that answer is exactly the signal we want.
        elsewhere = _answered_elsewhere(request, e)
        close_http_error(e)
        return CheckResult(
            state=STATE_UNREACHABLE if elsewhere else _classify(e.code, spec_invalid),
            detail=REDIRECTED_DETAIL if elsewhere else f"HTTP {e.code}",
            http_status=e.code,
            latency_ms=int((time.time() - started) * 1000),
            checked_at=_now_iso(),
        )
    except (urllib.error.URLError, OSError) as e:
        # No answer at all: the credential is unproven, not proven bad.
        return CheckResult(
            state=STATE_UNREACHABLE,
            detail=str(e)[:200],
            latency_ms=int((time.time() - started) * 1000),
            checked_at=_now_iso(),
        )
    except Exception as e:
        # Raised while the request was being put together, before any network.
        # Such a text can quote a header, and the header is the credential:
        # only the kind of error is kept.
        return CheckResult(
            state=STATE_UNREACHABLE,
            detail=type(e).__name__,
            latency_ms=int((time.time() - started) * 1000),
            checked_at=_now_iso(),
        )


# Markers that describe a self-hosted endpoint and must never resolve to a
# vendor URL. "openai-compatible-chat-ollama-local" contains both "openai" and
# "ollama"; without this guard it would be probed against api.openai.com.
SELF_HOSTED_MARKERS = ("openai-compatible", "-local", "localai")


def _same_host(a: str, b: str) -> bool:
    """Whether two URLs point at the same host (port included)."""
    try:
        return urllib.parse.urlparse(a).netloc.lower() == urllib.parse.urlparse(b).netloc.lower()
    except Exception:
        return False


def select_probe(provider: str) -> Optional[ProbeSpec]:
    """Pick the probe for a provider name, preferring the most specific marker.

    Returns None when the credential belongs to a self-hosted endpoint or to a
    provider with no known probe; the caller then falls back to base_url.
    """
    name = (provider or "").lower()
    if any(marker in name for marker in SELF_HOSTED_MARKERS):
        return None

    matches = [marker for marker in API_KEY_PROBES if marker in name]
    if not matches:
        return None
    # Sort by length then alphabetically so the choice never depends on dict order.
    return API_KEY_PROBES[sorted(matches, key=lambda m: (-len(m), m))[0]]


def check_api_key(
    provider: str,
    api_key: str,
    base_url: Optional[str] = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    opener: Optional[Callable] = None,
) -> CheckResult:
    """Ask the provider whether this API key is still accepted."""
    if not api_key:
        return CheckResult(state=STATE_UNSUPPORTED, detail="No API key", checked_at=_now_iso())
    if "\n" in api_key or "\r" in api_key:
        # The HTTP client refuses such a header and quotes the whole value in
        # its error. Nothing is sent, and the reason is said without the key.
        return CheckResult(state=STATE_UNREACHABLE, detail=LINE_BREAK_DETAIL, checked_at=_now_iso())

    spec = select_probe(provider)

    # An address declared on the connection outranks the provider name.
    # "azure-openai" matches "openai" by substring, and an "anthropic" behind a
    # proxy matches too: without this check the customer's key would leave here for
    # api.openai.com or api.anthropic.com, which is not where it should go.
    if spec is not None and base_url and not _same_host(base_url, spec.url):
        # Only the ADDRESS changes. The way of authenticating is still the vendor's:
        # Anthropic expects x-api-key and Gemini x-goog-api-key, and swapping that for a
        # generic Bearer would make the proxy refuse a perfectly valid key.
        spec = replace(spec, url=base_url.rstrip("/") + "/models")

    if spec is None:
        if not base_url:
            return CheckResult(
                state=STATE_UNSUPPORTED,
                detail=f"No known probe for '{provider}'",
                checked_at=_now_iso(),
            )
        # Unknown provider with a declared address: the OpenAI-compatible
        # catalog is the convention every one of them follows.
        spec = ProbeSpec(base_url.rstrip("/") + "/models")

    request = urllib.request.Request(spec.url, method=spec.method, data=spec.body)
    # Unredirected: urllib copies every other header to the target of a 3xx,
    # and the key must reach only the address it was meant for.
    request.add_unredirected_header(spec.auth_header, spec.auth_template.format(key=api_key))
    request.add_header("User-Agent", USER_AGENT)
    if spec.content_type:
        request.add_header("Content-Type", spec.content_type)

    return _execute(request, timeout, opener, spec.invalid_statuses)


def check_oauth_token(
    access_token: str,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    opener: Optional[Callable] = None,
) -> CheckResult:
    """Ask Google whether this access token is still alive.

    Answers the question directly instead of inferring liveness from the stored
    expiry, which is what the dashboard used to do.
    """
    if not access_token:
        return CheckResult(state=STATE_UNSUPPORTED, detail="No access token", checked_at=_now_iso())

    query = urllib.parse.urlencode({"access_token": access_token})
    request = urllib.request.Request(f"{GOOGLE_TOKENINFO}?{query}")
    request.add_header("User-Agent", USER_AGENT)
    # tokeninfo reports a dead token as 400, not 401.
    return _execute(request, timeout, opener, spec_invalid=(400,))



# Prefix the gateway uses to mark a credential encrypted at rest (AES-256-GCM,
# format enc:v1:<iv>:<ciphertext>:<tag>). Reading that value raw and sending it
# to the provider only gets a refusal that says nothing about the credential --
# it speaks of our inability to read it.
ENCRYPTED_PREFIX = "enc:"


def looks_encrypted(value: Any) -> bool:
    """True when the stored value is ciphertext, not the credential."""
    return isinstance(value, str) and value.startswith(ENCRYPTED_PREFIX)


def _unreadable(field_name: str) -> "CheckResult":
    """Honest result for what we could not even read."""
    return CheckResult(
        state=STATE_UNSUPPORTED,
        detail=(
            f"{field_name} is encrypted at rest by the gateway; "
            "not verifiable from here"
        ),
        checked_at=_now_iso(),
    )


def check_connection(
    conn: Any,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    opener: Optional[Callable] = None,
) -> CheckResult:
    """Validate whichever credential the connection actually carries."""
    if getattr(conn, "is_local", False):
        # Local instances are proven by their model catalog, not by a cloud API.
        return CheckResult(
            state=STATE_UNSUPPORTED,
            detail="Local instance: validated by model discovery",
            checked_at=_now_iso(),
        )

    if getattr(conn, "is_oauth", False) and getattr(conn, "access_token", None):
        if looks_encrypted(conn.access_token):
            return _unreadable("Access token")
        return check_oauth_token(conn.access_token, timeout=timeout, opener=opener)

    if getattr(conn, "has_api_key", False):
        if looks_encrypted(getattr(conn, "api_key", None)):
            return _unreadable("API key")
        return check_api_key(
            conn.provider,
            conn.api_key or "",
            base_url=getattr(conn, "base_url", None),
            timeout=timeout,
            opener=opener,
        )

    return CheckResult(
        state=STATE_UNSUPPORTED, detail="No credential to validate", checked_at=_now_iso()
    )
