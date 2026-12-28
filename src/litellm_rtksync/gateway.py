"""Domain: everything this synchronizer knows about the gateway it connects to.

This is the ONLY module of the package where divergence among the three siblings
is legitimate and stays. Dashboard, render, session, SSO and i18n are the same
text in all three; what changes is what exists behind this file — here a proxy
with an HTTP API and Postgres, in the siblings a SQLite on the gateway's disk.

It brings together what used to live in three separate modules (`client.py`,
`limits.py` and `engine.py`). Separate, they were three file names the siblings
did not have, and as long as the names differed no test could assert that the
rest was the same.

Why an API and not a database: the gateway keeps its state in Postgres through
Prisma, and the schema changes between versions — the token, team, credential
and model tables have changed shape more than once. Writing straight to the
table would ignore the invariants the proxy applies and would break on every
upgrade. The administrative API is the public contract, and it is what this
synchronizer uses.

Read-only: nothing here changes a key, limit or model.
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
    close_http_error,
)
from .identity import PRODUCT_NAME
from . import legacy
from .logs import get_logger
from .messages import Joined, Message
from .models import RegisteredModelRecord, VirtualKeyRecord, summarize


# ---------------------------------------------------------------------------
# Administrative API client
# ---------------------------------------------------------------------------
DEFAULT_TIMEOUT_SECONDS = 10.0
USER_AGENT = f"{PRODUCT_NAME}/1.0"

# The two routes by which the client recognizes the administrative API. Without
# them there is nothing to inspect; `/model/info` and `/router/settings` stay
# tolerant, because legitimate installs lack them.
ADMIN_ROUTES = ("/key/list", "/team/list")

# The server answered HTTP, but the route does not exist on it. Measured: 404 on
# the `gateway` component of a split deployment and on litellm-rs; 501 on
# litellm-gateway running alone.
NO_ADMIN_API_STATUSES = (404, 501)
REFUSED_CREDENTIAL_STATUSES = (401, 403)

# What to do when the address responds and the administrative API is not there.
NO_ADMIN_API_GUIDANCE = Message("engine.no_admin_api_hint")


# How far the /key/list pagination walks: at 100 keys per page, a million keys.
# Past that, it is the proxy that does not know where the list ends.
PAGE_LIMIT = 10_000

# Cap on one response. A page of keys or the model registry stay far below this;
# anything above it is another server, or a broken proxy.
BODY_LIMIT = 32 * 1024 * 1024

# How long a cycle may take adding up all reads: the interval between cycles,
# and never less than this (/health really calls each provider).
MIN_CYCLE_DEADLINE = 300.0
DEADLINE_EXCEEDED = Message("engine.deadline")

# Per thread: the dashboard asks from another thread while the cycle reads, and
# does not inherit its deadline.
_DEADLINE = threading.local()


@contextmanager
def read_deadline(seconds: float):
    """Every proxy read made in this block, on this thread, shares a single deadline."""
    previous = getattr(_DEADLINE, "end", None)
    _DEADLINE.end = time.monotonic() + seconds
    try:
        yield
    finally:
        _DEADLINE.end = previous


def time_left() -> Optional[float]:
    """Seconds until the end of the current deadline; ``None`` outside a cycle."""
    end = getattr(_DEADLINE, "end", None)
    return None if end is None else end - time.monotonic()


def _read_body(path: str, response: Any, status: int) -> bytes:
    """The body in chunks: stops at the cap or the deadline, not waiting for the rest."""
    # `read1` does one network read at a time; `read(n)` would wait for all n bytes,
    # and a proxy that sends one byte at a time would never let go.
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
        # `read1` does not report a body that ends before the announced length.
        raise http.client.IncompleteRead(b"".join(parts), response.length)
    return b"".join(parts)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Does not follow redirects: the 3xx comes back as an HTTP error.

    `urllib` resends the request headers to the target of a 3xx, `Authorization`
    included. Following would hand the master key to whoever the proxy pointed at —
    another host, another scheme — without anyone having decided that.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


# The client's default send: the same as `urlopen`, minus the redirect.
_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirect).open


class GatewayError(RuntimeError):
    """Failure talking to the proxy. Carries the status so the caller can decide.

    `status` is that of the HTTP response, when there was one; `None` means there
    was no response at all (no connection, timeout).
    """

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


class GatewayClient:
    """Reads the administrative state of this gateway's proxy.

    Only does GET. This synchronizer reports and validates; the operator is the one
    who changes a limit, key or model, on the gateway's own screens.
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
        # Administrative routes whose MOST RECENT read disproved the address: refused
        # credential, missing API, redirect or a response outside the format. The
        # dashboard asks `health()` from another thread while the cycle reads, hence the
        # lock.
        self._disproven_routes: set = set()
        self._lock = threading.Lock()

    # -- transport ----------------------------------------------------------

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
            # Inside the `try`: an address `urllib` does not accept raises right here, and
            # `health()` answers "no" instead of raising along with it.
            request = urllib.request.Request(url, method="GET")
            request.add_header("User-Agent", USER_AGENT)
            if self.master_key:
                request.add_header("Authorization", f"Bearer {self.master_key}")
            with send(request, timeout=probe_timeout) as response:
                status = getattr(response, "status", 200)
                body = _read_body(path, response, status).decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            close_http_error(e)
            if 300 <= e.code < 400:
                # The master key travels in the header of this request; the redirect target does
                # not receive it.
                target = e.headers.get("Location") if e.headers else None
                # The `Location` is text from whoever answered, and it goes to the log: with no
                # control characters (folded header line break, terminal escape sequence) it
                # cannot forge or color a line.
                target = ("".join(c if c.isprintable() else "?" for c in str(target))[:DETAIL_LIMIT]
                           if target else Message("engine.redirect_without_target"))
                raise GatewayError(
                    Message("engine.redirected", path=path, target=target, status=e.code),
                    status=e.code,
                ) from e
            if e.code in NO_ADMIN_API_STATUSES and path in ADMIN_ROUTES:
                # The server answered: saying "unreachable" would send the operator to look at
                # the network when what is wrong is the address.
                raise GatewayError(
                    Message("engine.no_admin_api", path=path, status=e.code,
                            hint=NO_ADMIN_API_GUIDANCE),
                    status=e.code,
                ) from e
            # A 401 here almost always means a wrong master key, and saying so saves the
            # operator from looking for the error in the wrong place.
            detail = Message("engine.master_key_refused") if e.code in REFUSED_CREDENTIAL_STATUSES else str(e)
            raise GatewayError(Joined([path, detail]), status=e.code) from e
        except (ValueError, http.client.InvalidURL) as e:
            # `http.client` refuses a header with a line break and writes the whole VALUE in
            # the message ("Invalid header value b'Bearer ...'"): that is the master key.
            # Only the type of the error leaves here, and without chaining the original —
            # its message would end up in the log and the history.
            # `InvalidURL` is an address with a space or control character: also refused
            # before reaching the network, and not a response that is not HTTP.
            raise GatewayError(Message("engine.request_not_built", path=path, error=type(e).__name__)) from None
        except (urllib.error.URLError, OSError) as e:
            remaining = time_left()
            if remaining is not None and remaining <= 0:
                raise GatewayError(Joined([path, DEADLINE_EXCEEDED])) from e
            raise GatewayError(Message("engine.unreachable", path=path, error=str(e))) from e
        except http.client.HTTPException as e:
            # Something answered on the port and did not speak HTTP, or cut the response off
            # halfway. Only the type: the error text is whatever the other side sent.
            raise GatewayError(Message("engine.not_http", path=path, error=type(e).__name__)) from None

        if not body.strip():
            return {}
        try:
            return json.loads(body)
        except ValueError as e:
            # The status goes along: the caller needs to know there was an HTTP response,
            # and not a dropped connection.
            raise GatewayError(Message("engine.not_json", path=path, error=str(e)), status=status) from e

    def _read_admin_route(self, path: str, params: Optional[Dict[str, Any]], has_expected_shape) -> Any:
        """GET on an administrative route, checking that whoever answered is the API.

        Any server returning 200 with an empty body or generic JSON made the cycle
        report "zero keys" with everything green. Here the response must have the shape
        of the administrative API, and the result of the read is recorded for `health()`
        — which is what `/healthz` and the dashboard card ask.
        """
        try:
            data = self._get(path, params)
        except GatewayError as e:
            # Only what liveliness does not see: the server answered HTTP and still did not
            # serve the read (2xx without the format, 3xx that is not followed, refused
            # credential, missing API). Dropped connections and 5xx errors stay out —
            # liveliness already flags the former, and the latter is the right proxy, in
            # trouble.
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

    # -- reading ------------------------------------------------------------

    def health(self) -> bool:
        """Whether the proxy responds AND the last administrative read did not disprove it.

        `/health/liveliness` is public in the gateway: it answers 200 with a wrong
        master key, and answers 200 on the component that has no administrative API.
        Alone, it left `/healthz` at 200 and the card ONLINE while every cycle failed.
        So the answer is also "no" while the most recent read of `/key/list` or
        `/team/list` has failed with a refused credential (401/403), missing
        administrative API (404/501), redirect (3xx) or a response outside the format;
        it goes back to "yes" when that read succeeds. Before any administrative read,
        only liveliness counts.
        """
        with self._lock:
            if self._disproven_routes:
                return False
        try:
            self._get("/health/liveliness")
        except GatewayError:
            return False
        # Again: an administrative read may have been refused while liveliness was
        # answering.
        with self._lock:
            return not self._disproven_routes

    def list_keys(self, page_size: int = 100) -> List[Dict[str, Any]]:
        """Virtual keys. Paginates to the end, because the API default is partial."""
        keys: List[Dict[str, Any]] = []
        page = 1
        previous_batch: Optional[List[Any]] = None
        while True:
            # An empty list is a normal state (install with no key); the ABSENCE of the list
            # is another server answering in place of the proxy.
            data = self._read_admin_route(
                "/key/list",
                {"page": page, "size": page_size, "return_full_object": "true"},
                lambda d: isinstance(d, dict) and isinstance(d.get("keys"), list),
            )
            batch = data["keys"]
            if not batch:
                break
            if batch == previous_batch:
                # The proxy did not honor the `page` parameter. Going on would pile up the same
                # keys, page after page, up to the cap.
                self._record_read("/key/list", disproven=True)
                raise GatewayError(Message("engine.same_page", path="/key/list", page=page), status=200)
            previous_batch = batch
            # With return_full_object the API returns objects; without it, strings.
            objects = [k for k in batch if isinstance(k, dict)]
            if not objects:
                # A page of identifiers only: the proxy HAS keys and did not honor
                # `return_full_object`. Discarding them all reported "zero keys" with everything
                # green. The identifiers do not go into the message.
                self._record_read("/key/list", disproven=True)
                raise GatewayError(
                    Message("engine.keys_without_fields", path="/key/list", count=len(batch)), status=200)
            keys.extend(objects)
            total_pages = data.get("total_pages") or 1
            try:
                last_page = int(total_pages)
            except (TypeError, ValueError, OverflowError):
                # Text, list, infinity or NaN where the API puts the number of pages. Only the
                # type: the value is whatever the other side sent.
                self._record_read("/key/list", disproven=True)
                raise GatewayError(
                    Message("engine.bad_total_pages", path="/key/list", type=type(total_pages).__name__),
                    status=200,
                ) from None
            if page >= last_page:
                break
            if page >= PAGE_LIMIT:
                # An absurd page total with pages that are always full never ends, and the cycle
                # holds the engine lock while it walks.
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
        """Registered models, with `litellm_params` (where the real key lives).

        An install with no model at all is a normal state — and the gateway answers
        **500** on this route in that case, not 200 with an empty list. Treating that as
        a failure would bring down the whole cycle of a freshly created install, so the
        absence of models becomes exactly what it is: no model.
        """
        try:
            data = self._get("/model/info")
        except GatewayError as e:
            if e.status in (404, 500):
                return []
            raise
        return self._list_from_body("/model/info", data, "data")

    def router_settings(self) -> Dict[str, Any]:
        """Current router configuration — this is where the fallbacks come from.

        Returns only `current_values`: the rest of the response is form metadata (type,
        description, options of each field) that serves the gateway's own admin screen,
        not this dashboard.

        An old proxy does not have the route, and a proxy with no router started
        answers 500. In both cases the honest answer is "no declared fallback", not
        bringing down the page: what disappears is the card content, never the card.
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
        """The proxy's OWN verdict on each registered model.

        Why this route exists in the client: `/model/info` **removes** the `api_key`
        field from the response — `remove_sensitive_info_from_deployment` does
        `deployment_dict["litellm_params"].pop("api_key", None)` before any masking. It
        is not masked, it is removed; neither the secret nor an `os.environ/NAME`
        reference reaches here. So validating a model's key from the registry is
        impossible by construction.

        The proxy is the one that has the secret. `/health` itself makes a real call to
        each provider and returns the result by `model_id`. The verdict now comes from
        whoever can issue it, instead of the screen saying "not verified" forever.

        Cost: one real call per model on each run. It stays under
        `CREDENTIAL_CHECK_ENABLED`, like the rest of live validation.

        It has its own timeout because this route talks to N providers in a single
        request; the client's 10 s default is meant for reading the registry, not for
        this.
        """
        try:
            data = self._get("/health", timeout=timeout)
        except GatewayError as e:
            # A version without the route, or a busy proxy: no verdict is a legitimate state
            # and must not bring down the whole cycle.
            if e.status in (404, 405):
                return {}
            raise
        return data if isinstance(data, dict) else {}

    def list_credentials(self) -> List[Dict[str, Any]]:
        """Named, reusable credentials (the credentials table)."""
        try:
            data = self._get("/credentials")
        except GatewayError as e:
            # Versions older than the credentials table do not expose the route.
            if e.status == 404:
                return []
            raise
        return self._list_from_body("/credentials", data, "credentials")

    @staticmethod
    def _list_from_body(path: str, data: Any, field_name: str) -> List[Dict[str, Any]]:
        """The `field_name` list of a body that has to be a JSON object.

        A body that arrived as a list, text or number raised AttributeError here, and
        the cycle boundary wrote off the whole cycle. Now it is the read of this route
        that fails, with its name.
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
# Coherence of the limit hierarchy
#
# The gateway accepts a limit at three levels — virtual key, team and the
# platform default — and **does not refuse** a key limit greater than that of
# the team containing it. The result is a limit that exists in the registry and
# does not hold in practice: what applies is always the most restrictive cap
# found on the request's path. A team with `rpm_limit=60` and a key with
# `rpm_limit=600` does not deliver 600; the operator thinks they configured 600
# and gets 60, with nothing saying otherwise. Here the levels are compared and
# each incoherence is named; nothing is fixed, because changing someone's limit
# is the operator's decision.
# ---------------------------------------------------------------------------

# Fields that exist at all three levels and for which "lower is more restrictive".
CAP_FIELDS = ("tpm_limit", "rpm_limit", "max_parallel_requests", "max_budget")

SEVERITY_INCOHERENT = "incoherent"
SEVERITY_UNCAPPED = "uncapped"
SEVERITY_OK = "ok"

# Level that declares the limit, in the zero-limit finding.
LEVEL_KEY = "key"
LEVEL_TEAM = "team"
LEVEL_PLATFORM = "platform default"


@dataclass
class Finding:
    """An incoherence between two levels, already in operator language."""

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
            # A declared ZERO limit: not an incoherence between levels, it is a level that
            # shuts the door by itself.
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
        return "no limit"
    if float(value).is_integer():
        return str(int(value))
    return f"{value:g}"


def _as_number(value: Any) -> Optional[float]:
    """Converts to a number, treating absence and empty text as "no limit".

    Zero is NOT absence: it is a declared zero limit. Measured against gateway
    1.115.0, a key with `max_budget: 0` gets HTTP 422 ("Budget has been exceeded")
    and one with `rpm_limit: 0` gets HTTP 429 on every request. Returning `None`
    here made the key that lets nothing through appear with no finding.
    """
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        # OverflowError: an integer that does not fit in a float.
        return None
    # NaN is not a limit: `nan < 0` is false, and the finding came out as "declares nan".
    return None if number != number or number < 0 else number


def _display_name(record: Dict[str, Any], *keys: str) -> str:
    """Readable name of a record, never returning the whole credential."""
    for key in keys:
        value = record.get(key)
        if not value:
            continue
        if key == "token":
            # With no alias, the only identifier is the token itself. It is there for the
            # operator to recognize the row, not to be copied: it goes masked, as in the
            # dashboard.
            text = str(value)
            return f"…{text[-6:]}" if len(text) > 6 else Message("engine.unnamed")
        return str(value)
    return Message("engine.unnamed")


def evaluate(
    keys: List[Dict[str, Any]],
    teams: List[Dict[str, Any]],
    platform_default: Optional[Dict[str, Any]] = None,
) -> CoherenceReport:
    """Compares each key with its team and with the platform default.

    There is a single rule, applied field by field: **the value at one level can
    never be greater than that of the level above**. When the key belongs to no
    team, the cap is the platform default; when there is no default either, the
    case is reported as "uncapped" — it is not an error, it is a choice worth
    seeing.
    """
    # The platform cap is configuration of THIS synchronizer (`PLATFORM_*`), not a
    # gateway field: there zero still means "no declared cap".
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
            cap_owner = "platform"

        for field_name in CAP_FIELDS:
            key_limit = _as_number(key.get(field_name))
            if key_limit is None:
                # A key with no limit inherits the one above; nothing to compare.
                continue
            if key_limit == 0:
                # Zero is the most serious finding there is: nothing gets through this key.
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

    # A team cannot exceed the platform default either.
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
                    Finding(team_name, "platform", field_name, team_limit, default_limit,
                           LEVEL_PLATFORM, SEVERITY_INCOHERENT, subject=LEVEL_TEAM)
                )

    return report


# ---------------------------------------------------------------------------
# Inspection engine
#
# The siblings **refresh** OAuth credentials, because their gateway stores
# tokens that expire and only someone outside notices when they die. This
# gateway has no consumer OAuth — the credentials are provider keys in the model
# registry and virtual keys issued by the proxy itself.
#
# So there is nothing to refresh here; there is something to **check**, and
# three things nobody checks on their own:
#
# 1. a virtual key expires silently, and the request only fails afterwards;
# 2. a provider key registered on a model may have been revoked, and the proxy
#    only finds out when it uses it;
# 3. a key limit greater than the team's exists in the registry and does not
#    hold in practice — the gateway accepts the setting without complaint.
# ---------------------------------------------------------------------------

ERROR_PREFIXES = {"FAILURE", "ERROR", *legacy.ERROR_TAGS}
WARNING_PREFIXES = {"WARNING", "WARN", *legacy.WARNING_TAGS}

# How much of the gateway error fits on the screen. `/health` returns the
# proxy's whole traceback along with the provider's message; the first line is
# the one that says what happened, the rest is noise for whoever operates it.
DETAIL_LIMIT = 160


def _classify_gateway_error(error: Any) -> Dict[str, str]:
    """Translates the error the gateway's `/health` returns into a screen state.

    Conservative on purpose: it only calls REFUSED what the provider said is an
    authentication problem. Any other failure becomes "unknown", because marking a
    good key invalid sends the operator to replace the wrong credential.
    """
    text = str(error or "").strip()

    # ONLY the header goes into the classification. `/health` pastes the proxy
    # traceback after the message, and a traceback has line numbers: any failure
    # whose trace passes through `File "...", line 401` would become "refused key"
    # on the screen, and the operator would go replace a credential that was fine.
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
    """The level follows the prefix: with LOG_LEVEL=WARNING the failure still shows up."""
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
        # The button on the screen and cron call this same instance, and the web server
        # serves on threads. One cycle at a time.
        self._lock = threading.Lock()

    def sync_all(self) -> Dict[str, Any]:
        with self._lock:
            try:
                with read_deadline(max(MIN_CYCLE_DEADLINE, self.settings.sync_interval)):
                    return self._sync_all_locked()
            except Exception as e:
                # Cycle boundary. A malformed payload or an unexpected type is a cycle that
                # failed, not the death of whoever drives it: the scheduler, the daemon loop and
                # the screen button all call through here.
                detail = " ".join(str(e).split())[:DETAIL_LIMIT]
                error = Message("engine.unexpected_error", type=type(e).__name__, detail=detail)
                log_msg("FAILURE", f"Cycle interrupted by {error}")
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

        # Each read degrades on its own. A route unavailable in one proxy version must
        # not erase what the others already answered — the cycle says what it managed to
        # see and what it did not.
        raw_keys = self._read(Message("engine.read_keys"), self.client.list_keys, digest,
                                  ("keys", "expiring", "limit_findings"))
        teams = self._read(Message("engine.read_teams"), self.client.list_teams, digest,
                          ("teams", "limit_findings"))
        raw_models = self._read(Message("engine.read_models"), self.client.list_models, digest,
                                   ("models", "invalid_credentials"))

        if raw_keys is None and teams is None and raw_models is None:
            # Nothing answered: the proxy is down, and there is nothing to report.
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

        log_msg("INFO", f"Inspecting {len(keys)} key(s), {len(teams)} team(s) and "
                        f"{len(models)} model(s) at {self.settings.litellm_url}")

        # 1. Virtual keys close to their end or already expired.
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
                    # The state came from a zero limit (rpm, tpm or parallelism), not from the
                    # `blocked` field: whoever looks for the blocked key on the proxy screen will
                    # not find it.
                    note = Message("engine.zero_limit")
                detail["actions"].append(note)
                log_msg("WARNING" if state != "expired" else "FAILURE",
                        f"[key · {key.alias}] {note}")
            digest["details"].append(detail)

        # 2. Provider keys declared on the models.
        if self.settings.validate_credentials:
            self._check_models(models, digest)

        # 3. Limit coherence.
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
        """Runs a read, recording the failure instead of propagating it."""
        try:
            return reader()
        except GatewayError as e:
            log_msg("FAILURE", f"Could not read {label}: {e}")
            digest["errors"].append(Joined([label, e.args[0]]))
            digest["unknown"].extend(name for name in feeds if name not in digest["unknown"])
            return None

    def _gateway_verdicts(
        self, models: List[RegisteredModelRecord]
    ) -> Optional[Dict[str, Dict[str, str]]]:
        """Asks the proxy what IT thinks of each model, by `model_id`.

        It exists because the question has no answer on this side: `/model/info`
        removes `api_key` from the response, so the registry never brings the secret
        nor the environment reference. Whoever has the key is the one who can test it
        — the proxy. This function translates its `/health` into the same state
        vocabulary the local probe uses, so the screen does not need to know where the
        verdict came from.
        """
        if not models:
            return {}
        # A single request, but it talks to N providers: the registry read timeout does
        # not fit here, and blowing it would turn a whole cycle into an error because of
        # one slow provider.
        probe_timeout = max(30.0, self.settings.validation_timeout * len(models))
        try:
            health = self.client.health_check(timeout=probe_timeout)
        except GatewayError as e:
            log_msg("WARNING", f"Could not get the gateway verdict: {e}")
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
        # It is only worth asking the gateway if there is a model whose secret this side
        # cannot see — which, with the current gateway, is every model.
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
                    # No verdict from anyone: the key is not in the registry and the gateway did not
                    # answer for this model. Saying "invalid" would be making it up; "not checked"
                    # is what actually happened.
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
# Resilience combos, in this gateway's shape
# ---------------------------------------------------------------------------

# The three fallback types of the gateway router, in the order the screen shows
# them. The value is the translation KEY of the label; `general` has no label
# because it is the common case and naming the obvious only takes up the line.
FALLBACK_KINDS = (
    ("fallbacks", "general", ""),
    ("context_window_fallbacks", "context_window", "combos.kind_context_window"),
    ("content_policy_fallbacks", "content_policy", "combos.kind_content_policy"),
)


def fallback_combos(router_settings: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Resilience combos of the gateway, called FALLBACKS here.

    The concept exists and is exactly the same as in the siblings: a main model and
    the cascade that takes over when it fails. What changes is the name and the
    place — in this gateway it lives in `router_settings`, and arrives through
    `GET /router/settings` as `[{"main-model": ["backup-1", "backup-2"]}]`.

    There are three distinct lists, and joining them into one without saying which
    is which would be a lie: `context_window_fallbacks` only fires when the window
    overflows and `content_policy_fallbacks` only when the policy refuses. The type
    travels in the record so the screen can mark it.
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
