"""Records the dashboard shows: connections, virtual keys and models.

Each gateway returns its JSON in its own shape -- one nests the provider address
in ``providerSpecificData``, another returns relational columns, a third keeps
no connection at all and only returns MODELS, each declaring where it goes. This
file is the common lens: the DERIVED properties (``is_oauth``,
``remaining_seconds``, ``health_status``, ``provider``) answer the same question
with the same rule in all three products, so the screen does not change its mind
depending on the gateway behind it.

Reading a format is tolerance: when two gateways write the same thing under
different names, both names are accepted and the missing field simply does not
answer. Deciding what it MEANS is a business rule, and there is only one
business rule.

No projection carries a credential: ``to_dict`` says whether there is a key,
never which one, and a virtual key is identified by its alias, name or id --
never by the token prefix, which is a piece of the secret.
"""

import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

# Margin within which a credential already counts as "expiring" on the screen.
# It applies to the connection and to the virtual key, so that the same deadline
# paints the same yellow on both cards.
EXPIRING_SOON_SECONDS = 900

# Health vocabulary. It is the same text the render uses as the badge and
# translation key: a state missing from its map shows up as unknown, so making
# up a name here erases the information on the screen.
HEALTH_ACTIVE = "active"
HEALTH_EXPIRING_SOON = "expiring_soon"
HEALTH_EXPIRED = "expired"
HEALTH_NO_EXPIRATION = "no_expiration"
HEALTH_BLOCKED = "blocked"
HEALTH_OVER_BUDGET = "over_budget"
HEALTH_RATE_LIMITED = "rate_limited"
HEALTH_INVALID = "invalid"
HEALTH_UNREACHABLE = "unreachable"
HEALTH_NOT_CHECKED = "not_checked"
HEALTH_UNKNOWN = "unknown"
# There is a stored deadline and it cannot be read: not the same as "no expiry".
HEALTH_UNKNOWN_EXPIRY = "unknown_expiry"
# The operator switched the connection off in the gateway.
HEALTH_DISABLED = "disabled"

# States a gateway stamps on an account it will not route to again on its own.
# They outrank an earlier probe of ours that said the credential was fine.
TERMINAL_STATUSES = ("expired", "banned", "deactivated")
# Kinds of gateway test error that never judged the credential. "upstream_error"
# is the kind of a test that could not reach the address; a refused key gets
# "upstream_auth_error".
NOT_A_REFUSAL = ("network_error", "upstream_unavailable", "upstream_rate_limited", "upstream_error")
# A gateway that records no kind says it in the message of its connection test:
# these mean that nothing answered, so nobody judged the credential.
NO_ANSWER_ERRORS = ("fetch failed", "aborted due to timeout", "proxy test", "invalid proxy url")

# Provider names that suggest a local instance or one compatible with the OpenAI
# API. The marker alone proves nothing: "ollama" is also the name of the hosted
# service, which must never be probed at /api/tags.
LOCAL_PROVIDER_MARKERS = ("ollama", "vllm", "lmstudio", "llamacpp", "localai", "openai-compatible")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "0.0.0.0", "::1", "host.docker.internal", ".local")


def host_of(address: str) -> str:
    """Host name of an address written with or without a scheme; "" when there is none."""
    try:
        return urlsplit(address if "://" in address else f"//{address}").hostname or ""
    except ValueError:
        return ""


def parse_instant(value: Any) -> Optional[datetime]:
    """Reads an instant in ISO-8601 or epoch, tolerating both forms.

    A numeric epoch stored as TEXT is the origin of the class of defect that gave
    rise to this family of projects: whoever only understands ISO returns nothing,
    and the screen starts saying "no expiry" for a credential that has a deadline
    and is running out. A value that cannot be read becomes ``None`` -- never an
    exception, which would bring down the whole page because of one crooked field.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            seconds = float(value)
        except OverflowError:
            # A JSON integer too large to become a float.
            return None
        if seconds <= 0:
            return None
        # Seconds versus milliseconds heuristic: 1e11 seconds is the year 5138, so
        # anything above that can only be milliseconds.
        if seconds >= 1e11:
            seconds /= 1000.0
        try:
            return datetime.fromtimestamp(seconds, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        return parse_instant(float(text))
    except ValueError:
        pass
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    # A timestamp with no time zone is read as UTC, the time zone the gateways write
    # in. Assuming the machine's time zone would make the same data mean different
    # times on two servers.
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def to_epoch_ms(value: Any) -> Optional[int]:
    """The same instant in epoch milliseconds, which is how the dashboard compares."""
    moment = parse_instant(value)
    return int(moment.timestamp() * 1000) if moment is not None else None


def _unreadable_expiry(value: Any) -> bool:
    """Whether there is a stored deadline that cannot be read -- unlike having none."""
    return value not in (None, "") and to_epoch_ms(value) is None


@dataclass
class ConnectionRecord:
    """A connection to the provider, seen through the dashboard's lens.

    The source changes with the gateway: a ``providerConnections`` row with the
    whole JSON in one column, a relational row already resolved into a dictionary,
    or the grouping of models by destination when the gateway keeps no connection
    at all (see ``group_connections``). What does not change is what the screen asks.
    """

    id: str = ""
    provider: str = ""
    name: str = ""
    created_at: str = ""
    updated_at: str = ""
    data_raw: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    # "oauth" or "api_key" when the gateway stores the credential encrypted: whoever
    # reads the database fills it in, because `data` does not deliver it.
    encrypted_credential: str = ""
    # Columns the gateway keeps beside the payload ("isActive", "email"). Read
    # only: what is in `data` is written back to the gateway, this is not.
    columns: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        # A gateway that stores the payload as text delivers raw JSON here. Crooked
        # JSON must not bring down the reading of all the other connections.
        if self.data_raw and not self.data:
            try:
                self.data = json.loads(self.data_raw)
            except Exception:
                self.data = {}

    @classmethod
    def from_row(cls, row: Dict[str, Any]) -> "ConnectionRecord":
        """Builds the record from the dictionary the gateway read returns."""
        return cls(
            id=str(row.get("id", "")),
            provider=str(row.get("provider", "")),
            name=str(row.get("name") or row.get("provider") or ""),
            created_at=str(row.get("createdAt") or ""),
            updated_at=str(row.get("updatedAt") or ""),
            data=dict(row),
        )

    @property
    def is_disabled(self) -> bool:
        """Whether the operator switched the connection off in the gateway."""
        value = self.columns.get("isActive", self.data.get("isActive"))
        return value is False or value == 0

    @property
    def is_oauth(self) -> bool:
        """Whether the connection authenticates with an OAuth token flow."""
        return self.encrypted_credential == "oauth" or bool(self.data.get("refreshToken") or self.data.get("accessToken"))

    @property
    def has_api_key(self) -> bool:
        """Whether the connection authenticates with a static API key."""
        return self.encrypted_credential == "api_key" or bool(self.data.get("apiKey"))

    @property
    def api_key(self) -> Optional[str]:
        return self.data.get("apiKey")

    @property
    def access_token(self) -> Optional[str]:
        return self.data.get("accessToken")

    @property
    def refresh_token(self) -> Optional[str]:
        return self.data.get("refreshToken")

    @property
    def base_url(self) -> Optional[str]:
        """Provider address, wherever the gateway stored it.

        One of the gateways nests it in ``providerSpecificData``; reading only the root,
        no local instance showed its models.
        """
        specific = self.data.get("providerSpecificData")
        if isinstance(specific, dict):
            nested = specific.get("baseUrl") or specific.get("baseURL")
            if nested:
                return nested
        return (
            self.data.get("baseUrl")
            or self.data.get("baseURL")
            or self.data.get("base_url")
            or None
        )

    @property
    def api_base(self) -> Optional[str]:
        """The same address under the name the model registry uses."""
        return self.base_url

    @property
    def is_local(self) -> bool:
        """Whether the connection really points to an instance on this machine.

        The address classifies it, not the provider name. Only when no address was
        declared does a marker like "openai-compatible" -- which has no hosted
        counterpart -- count on its own.
        """
        base_url = str(self.base_url or "").lower()
        if base_url:
            host = host_of(base_url)
            if ":" in host:
                # An IPv6 literal: only the loopback is this machine, however it ends.
                return host.split("%")[0] in ("::1", "::ffff:127.0.0.1")
            if any(name in base_url for name in LOCAL_HOSTS):
                return True
            # A single-word host is a service of the same container network or a
            # LAN short name, never a public service. Only a connection with no
            # credential is taken for one: its probe sends nothing secret there,
            # and an account with a credential keeps being checked as one.
            # A connection grouped from registered models comes from a gateway
            # that never shows its keys: it is not known to have none.
            if self.has_api_key or self.is_oauth or self.credential_name or "registeredModels" in self.data:
                return False
            # "0x08080808" and "134744072" are addresses to the resolver, not names.
            return bool(host) and "." not in host and not re.fullmatch(r"[0-9]+|0x[0-9a-f]*", host)
        # No address: "openai-compatible" only exists self-hosted, while "ollama"
        # without a baseUrl is the cloud account.
        return "openai-compatible" in self.provider.lower()

    @property
    def local_models(self) -> List[str]:
        """Models discovered on the local instance in the last sweep."""
        models = self.data.get("discoveredModels") or self.data.get("models") or []
        if isinstance(models, str):
            return [models]
        return [str(m) for m in models if m]

    @property
    def credential_name(self) -> Optional[str]:
        """Name the operator gave the credential in the gateway -- never its value."""
        name = self.data.get("credentialName")
        return str(name) if name else None

    @property
    def models(self) -> List["RegisteredModelRecord"]:
        """Models served by this destination, when the connection came from grouping."""
        return list(self.data.get("registeredModels") or [])

    @property
    def model_names(self) -> List[str]:
        return [model.name for model in self.models]

    @property
    def identity(self) -> str:
        """Grouping key of the destination: provider plus address."""
        return f"{self.provider}|{self.api_base or ''}"

    @property
    def egress_status(self) -> str:
        """How this account goes out to the internet: ``bound``, ``shared`` or ``unknown``.

        Read-only: the gateway controls the binding. One keeps the switches in columns
        of the connection itself (``proxyEnabled``, ``perKeyProxyEnabled``) with the
        binding already resolved in ``egressProxy``; another keeps everything in
        ``providerSpecificData``. It is shown because an account that shares the same
        egress address with all the others is precisely the state the operator needs to
        notice before the provider does.
        """
        if self.data.get("proxyEnabled") is True or self.data.get("perKeyProxyEnabled") is True:
            return "bound" if self.data.get("egressProxy") else "shared"
        specific = self.data.get("providerSpecificData")
        if isinstance(specific, dict):
            if specific.get("connectionProxyEnabled") is True and specific.get("proxyPoolId"):
                return "bound"
            return "shared"
        return "shared" if "proxyEnabled" in self.data else "unknown"

    @property
    def egress_binding(self) -> Optional[str]:
        """Name or identifier of the bound egress, when there is one."""
        binding = self.data.get("egressProxy")
        if binding:
            return str(binding)
        specific = self.data.get("providerSpecificData")
        if not isinstance(specific, dict):
            return None
        if specific.get("connectionProxyEnabled") is not True:
            return None
        pool = specific.get("proxyPoolId")
        return str(pool) if pool else None

    @property
    def expires_at_ms(self) -> Optional[int]:
        """Expiry normalized to epoch milliseconds, however it comes."""
        return to_epoch_ms(self.data.get("expiresAt"))

    @property
    def remaining_seconds(self) -> Optional[int]:
        """Seconds left before the credential expires."""
        expires = self.expires_at_ms
        if expires is None:
            return None
        return int((expires - int(time.time() * 1000)) / 1000)

    @property
    def expiry_unreadable(self) -> bool:
        return _unreadable_expiry(self.data.get("expiresAt"))

    @property
    def is_expired(self) -> bool:
        """Whether the credential has already expired."""
        remaining = self.remaining_seconds
        return remaining is not None and remaining <= 0

    @property
    def last_refresh_at(self) -> Optional[str]:
        """When the credential was last refreshed.

        Without exposing this, the dashboard says "0 refreshed" and there is no way to
        know whether the last refresh was a minute or a week ago.
        """
        return self.data.get("lastRefreshAt") or None

    @property
    def last_checked_at(self) -> Optional[str]:
        """The newest record of a check: our probe or the gateway's own test. Not a renewal."""
        stamps = [self.data.get(name) for name in ("credentialCheckedAt", "lastTested")]
        stamps = [stamp for stamp in stamps if stamp]
        oldest = datetime.min.replace(tzinfo=timezone.utc)
        return max(stamps, key=lambda stamp: parse_instant(stamp) or oldest) if stamps else None

    @property
    def refused_by_gateway(self) -> bool:
        """Whether the gateway's own mark says the credential was turned down."""
        stamp = str(self.data.get("testStatus") or "").lower()
        if stamp in ("invalid", "failed"):
            return True
        if stamp != "error":
            return False
        kind = self.data.get("lastErrorType")
        if kind:
            return kind not in NOT_A_REFUSAL
        message = str(self.data.get("lastError") or "").lower()
        return not any(marker in message for marker in NO_ANSWER_ERRORS)

    @property
    def accepted_by_probe(self) -> bool:
        """Our probe accepted the credential and the gateway has recorded no error since."""
        if self.credential_state != "valid":
            return False
        error = parse_instant(self.data.get("lastErrorAt"))
        check = parse_instant(self.data.get("credentialCheckedAt"))
        return not (error and check and error > check)

    @property
    def credential_state(self) -> Optional[str]:
        """Result of the last live validation of the credential, when there was one.

        This field is written by this dashboard's probe, never by the gateway.
        """
        state = self.data.get("credentialState")
        return str(state) if state else None

    @property
    def rate_limit_active(self) -> bool:
        """Whether the rate-limit lock still holds at this instant.

        ``rateLimitedUntil`` is a DEADLINE, not a flag: it stores the moment the
        provider window reopens. Treating the mere presence of the field as "limited"
        left the connection yellow forever after the first 429, because nothing erases
        the mark when the deadline passes.
        """
        until = to_epoch_ms(self.data.get("rateLimitedUntil"))
        if until is None:
            return False
        return until > int(time.time() * 1000)

    def diagnosis(self, refresh_margin: int) -> Tuple[str, Dict[str, Any]]:
        """Why the connection was or was not renewed: a translation key and its values.

        ``eta`` is in seconds; the screen words it.
        """
        if self.is_disabled:
            return "reason.disabled", {}
        if self.encrypted_credential:
            return "reason.encrypted", {}
        if self.health_status == HEALTH_INVALID:
            # The words of a probe that accepted the key do not explain a refusal.
            detail = None if self.credential_state == "valid" else self.data.get("credentialDetail")
            return "reason.rejected", {"detail": detail or self.data.get("testStatus") or ""}
        if self.is_local:
            # The probe says whether the instance responded, not the size of the catalog:
            # a new install, up and with no model downloaded, returns an empty list with
            # HTTP 200.
            if self.credential_state == HEALTH_UNREACHABLE or self.data.get("testStatus") == "unreachable":
                return "reason.local_unreachable", {}
            if self.local_models:
                return "reason.local_ok", {"count": len(self.local_models)}
            # "Answered" only after a probe that did: a new row has not been asked yet.
            if self.data.get("testStatus") not in ("active", "ok", "success"):
                return "reason.local_not_checked", {}
            return "reason.local_empty", {}
        if not self.is_oauth:
            return "reason.api_key", {}
        remaining = self.remaining_seconds
        if remaining is None:
            return ("reason.unreadable_expiry" if self.expiry_unreadable else "reason.no_expiry"), {}
        if remaining <= 0:
            return "reason.expired", {}
        margin = max(1, refresh_margin // 60)
        if remaining <= refresh_margin:
            return "reason.inside_margin", {"margin": margin}
        return "reason.outside_margin", {"margin": margin, "eta": remaining - refresh_margin}

    @property
    def health_status(self) -> str:
        """Semantic classification of the connection state.

        A live validation beats everything: a key the provider refuses is broken, no
        matter what the gateway stamped last. Local instances are classified before the
        API key branch because they carry a facade key and would never reach the test
        that is theirs.
        """
        if self.is_disabled:
            return HEALTH_DISABLED
        stamp = str(self.data.get("testStatus") or "").lower()
        if stamp == "credits_exhausted":
            return HEALTH_OVER_BUDGET
        if stamp in TERMINAL_STATUSES:
            return HEALTH_INVALID

        probed = self.credential_state
        if probed in (HEALTH_INVALID, HEALTH_RATE_LIMITED, HEALTH_UNREACHABLE):
            return probed
        refused = self.refused_by_gateway

        if self.is_local:
            # "unreachable" is written when the model catalog does not respond.
            stamped = self.data.get("testStatus")
            if stamped == "unreachable":
                return HEALTH_UNKNOWN
            # A freshly created connection was never probed, and with the scheduler off it
            # may never be: saying "active" claims a health nobody saw.
            return HEALTH_ACTIVE if stamped in ("active", "ok", "success") else HEALTH_NOT_CHECKED

        if self.is_oauth:
            # The gateway may already have stamped the connection as refused. **Without a
            # live probe saying otherwise**, its stamp is the best information there is --
            # ignoring it showed as healthy a credential the gateway itself knows is broken.
            # But live validation wins: the stamp is from the last error and does not expire
            # by itself, so honoring it after the probe approved the credential would
            # repeat, the other way around, the contradiction between screen and database
            # that this file exists to avoid.
            if refused and not self.accepted_by_probe:
                return HEALTH_INVALID
            remaining = self.remaining_seconds
            if remaining is None:
                return HEALTH_UNKNOWN_EXPIRY if self.expiry_unreadable else HEALTH_NO_EXPIRATION
            if remaining <= 0:
                return HEALTH_EXPIRED
            if remaining < EXPIRING_SOON_SECONDS:
                return HEALTH_EXPIRING_SOON
            return HEALTH_ACTIVE

        if self.data.get("apiKey"):
            # The same rule as the token accounts: the gateway's refusal stands
            # until a later probe of ours says otherwise.
            if refused and not self.accepted_by_probe:
                return HEALTH_INVALID
            if self.rate_limit_active:
                return HEALTH_RATE_LIMITED
            # Never probed: say so, instead of claiming a health nobody saw.
            return HEALTH_ACTIVE if probed == "valid" else HEALTH_NOT_CHECKED

        # One gateway writes "ok", another writes "active"; both mean the same thing.
        stamped = self.data.get("testStatus")
        return HEALTH_ACTIVE if stamped in ("active", "ok", "success") else HEALTH_UNKNOWN

    def to_dict(self) -> Dict[str, Any]:
        """Explicit projection of the destination. No credential goes in here -- only its name."""
        return {
            "provider": self.provider,
            "apiBase": self.api_base,
            "credentialName": self.credential_name,
            "models": self.model_names,
        }


@dataclass
class VirtualKeyRecord:
    """The virtual key the client presents to the gateway, seen by the dashboard.

    It does NOT renew: it is born with a deadline (or none) and expires, or stays
    valid until someone disables it. That is why the "last refresh" column of the
    table carries the ISSUE date here -- it is the only timestamp the key has, and
    the column exists to match the siblings'.

    The token material never reaches this object: the gateway read does not even
    load the column where it lives.
    """

    data: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_row(cls, row: Dict[str, Any]) -> "VirtualKeyRecord":
        return cls(data=dict(row))

    @property
    def id(self) -> str:
        return str(self.data.get("id") or "")

    @property
    def name(self) -> str:
        """How the key identifies itself on the screen: its given name, else the id.

        The id is a UUID -- it identifies without revealing anything. The token prefix
        would be more recognizable and is out of the question: it is a piece of the
        secret.
        """
        return str(self.data.get("name") or self.id)

    @property
    def alias(self) -> str:
        """The alias the gateway stores, when the registry has one.

        With no alias and no name, what is left is the END of the token -- the last
        characters identify the row for whoever issued it and do not rebuild the
        secret. The beginning, which is what serves to authenticate, never appears.
        """
        for field_name in ("key_alias", "key_name"):
            if self.data.get(field_name):
                return str(self.data[field_name])
        token = str(self.data.get("token") or "")
        return f"…{token[-6:]}" if token else "—"

    @property
    def team_id(self) -> Optional[str]:
        value = self.data.get("team_id")
        return str(value) if value else None

    @property
    def created_at(self) -> Optional[str]:
        """When the key was issued -- the only timestamp it has."""
        return (
            self.data.get("createdAt")
            or self.data.get("created_at")
            or self.data.get("created_by_at")
            or None
        )

    @property
    def issued_at(self) -> Optional[str]:
        """The same issue instant, under the name the table uses."""
        return self.created_at

    @property
    def last_used_at(self) -> Optional[str]:
        return self.data.get("lastUsedAt")

    @property
    def machine_id(self) -> str:
        """The machine the gateway bound this key to.

        It is not a credential: it is a fingerprint of the install, which the gateway
        itself returns when it issues the key. It appears in the modal because it is
        what explains why a key copied to another machine stops working.
        """
        return str(self.data.get("machineId") or "")

    @property
    def revoked(self) -> bool:
        """Whether the gateway already refuses this key, by any of the paths.

        Revoked, banned and disabled are different paths to the same observable fact:
        the key is no longer accepted. Some gateways have all three fields and some
        only have the active flag; what does not exist simply does not answer.
        """
        return bool(
            self.data.get("revokedAt")
            or self.data.get("isBanned")
            or self.data.get("isActive") is False
        )

    @property
    def blocked(self) -> bool:
        """Whether the key is blocked by the gateway without having been revoked."""
        return bool(self.data.get("blocked"))

    @property
    def spend(self) -> float:
        """How much this key has already spent, when the gateway accounts for it."""
        try:
            return float(self.data.get("spend") or 0.0)
        except (TypeError, ValueError, OverflowError):
            return 0.0

    @property
    def max_budget(self) -> Optional[float]:
        """Declared spend cap. Zero is a ZERO cap, not the absence of a cap.

        Measured: with `max_budget: 0` the gateway refuses every request of the key
        ("Budget has been exceeded"). Only the absence of the field is "not declared".
        """
        try:
            limit = float(self.data.get("max_budget"))
        except (TypeError, ValueError, OverflowError):
            # OverflowError: an integer that does not fit in a float. It is not a cap that
            # can be compared, and it must not bring down the whole cycle.
            return None
        return limit if limit >= 0 else None

    @property
    def budget_exhausted(self) -> bool:
        limit = self.max_budget
        return limit is not None and self.spend >= limit

    @property
    def zero_limit(self) -> bool:
        """Whether the key declares a ZERO limit on requests, tokens or parallelism.

        Zero is not "no limit": the gateway refuses every request of such a key, and so
        it counts as blocked. A missing field does not count.
        """
        for field_name in ("rpm_limit", "tpm_limit", "max_parallel_requests"):
            value = self.data.get(field_name)
            if value is None or isinstance(value, bool):
                continue
            try:
                if float(value) == 0:
                    return True
            except (TypeError, ValueError, OverflowError):
                continue
        return False

    @property
    def scopes(self) -> List[str]:
        return [str(s) for s in (self.data.get("scopes") or [])]

    @property
    def allowed_models(self) -> List[str]:
        return [str(m) for m in (self.data.get("allowedModels") or [])]

    @property
    def model_access_mode(self) -> str:
        return str(self.data.get("modelAccessMode") or "all")

    @property
    def expires_at_ms(self) -> Optional[int]:
        """Key deadline in epoch milliseconds, when the gateway declares one."""
        return to_epoch_ms(self.data.get("expiresAt") or self.data.get("expires"))

    @property
    def expiry_unreadable(self) -> bool:
        return _unreadable_expiry(self.data.get("expiresAt") or self.data.get("expires"))

    @property
    def remaining_seconds(self) -> Optional[int]:
        """Seconds until expiry, or ``None`` when no deadline is declared."""
        expires = self.expires_at_ms
        if expires is None:
            return None
        return int((expires - int(time.time() * 1000)) / 1000)

    def health(self, margin_seconds: int = EXPIRING_SOON_SECONDS) -> str:
        """State of the key, in the same vocabulary the connections use.

        The order matters: refusal and blocking are accomplished facts; the deadline
        comes after; an exhausted budget comes last, because an expired and exhausted
        key is, first of all, an expired key.

        The last case -- a key with no declared deadline at all -- is what the siblings
        still count in different ways, and it is the last divergence of this file: one
        says "no expiry" and the other says "active". An undeclared expiry is not an
        infinite one, and as long as one's screen cannot draw the other's state,
        swapping the word here would erase the information instead of unifying it.
        """
        if self.revoked:
            return HEALTH_INVALID
        if self.blocked or self.zero_limit:
            return HEALTH_BLOCKED
        remaining = self.remaining_seconds
        if remaining is not None:
            if remaining <= 0:
                return HEALTH_EXPIRED
            if remaining < margin_seconds:
                return HEALTH_EXPIRING_SOON
        if self.budget_exhausted:
            return HEALTH_OVER_BUDGET
        if self.expiry_unreadable:
            return HEALTH_UNKNOWN_EXPIRY
        return HEALTH_ACTIVE

    def health_status(self, margin_seconds: int = EXPIRING_SOON_SECONDS) -> str:
        """The key state, with the margin the dashboard uses to warn."""
        return self.health(margin_seconds)

    def to_dict(self, margin_seconds: int = EXPIRING_SOON_SECONDS) -> Dict[str, Any]:
        """Explicit projection of the key. The token never leaves here."""
        expires = self.expires_at_ms
        return {
            "alias": self.alias,
            "teamId": self.team_id,
            "expiresAt": (
                datetime.fromtimestamp(expires / 1000, tz=timezone.utc).isoformat()
                if expires is not None
                else None
            ),
            "remainingSeconds": self.remaining_seconds,
            "blocked": self.blocked,
            "spend": self.spend,
            "maxBudget": self.max_budget,
            "healthStatus": self.health(margin_seconds),
            "models": [str(m) for m in (self.data.get("models") or [])],
            "tpmLimit": self.data.get("tpm_limit"),
            "rpmLimit": self.data.get("rpm_limit"),
        }


@dataclass
class RegisteredModelRecord:
    """A model from the gateway catalog, with the connection that serves it.

    A model has no health or expiry of its own: it answers as long as the
    credential of the connection that publishes it is accepted. So status,
    remaining validity and last refresh are INHERITED from the owning connection --
    and the modal says which connection they came from, so nobody reads the row as
    a verdict on the model itself.
    """

    data: Dict[str, Any] = field(default_factory=dict)
    connection: Optional[ConnectionRecord] = None

    @classmethod
    def from_row(
        cls, row: Dict[str, Any], connection: Optional[ConnectionRecord] = None
    ) -> "RegisteredModelRecord":
        return cls(data=dict(row), connection=connection)

    @classmethod
    def from_entry(
        cls, entry: Dict[str, Any], connection: Optional[ConnectionRecord] = None
    ) -> "RegisteredModelRecord":
        return cls(data=dict(entry), connection=connection)

    @property
    def id(self) -> str:
        """Registry identifier.

        Where there is a deployment, ITS id is what identifies the row: two registry
        entries can publish the same model name, and the gateway treats that as a
        feature, not an error.
        """
        info = self.data.get("model_info")
        if isinstance(info, dict) and info.get("id"):
            return str(info["id"])
        return str(self.data.get("id") or "")

    @property
    def model_id(self) -> str:
        """The same id, under the name the health verdict looks it up by."""
        return self.id

    @property
    def name(self) -> str:
        """How the registry entry identifies itself on the screen.

        The dash at the end is not decoration: `id` falls back to an empty string when
        the gateway returns neither `model_info.id` nor `id`, and without it the grid
        cell would be blank -- the operator would read a row without knowing which
        registry entry it refers to. A dash is the same signal the rest of the
        dashboard uses for "not declared".
        """
        return str(self.data.get("name") or self.data.get("model_name")
                   or self.id or "—")

    @property
    def params(self) -> Dict[str, Any]:
        """Registry parameters, when the gateway returns them as a block."""
        value = self.data.get("litellm_params")
        return value if isinstance(value, dict) else {}

    @property
    def provider(self) -> str:
        """Who serves the model: the declared field, or the prefix of the technical name."""
        declared = self.data.get("provider")
        if declared:
            return str(declared)
        model = str(self.params.get("model") or "")
        return model.split("/", 1)[0] if "/" in model else model

    @property
    def source(self) -> str:
        """Where the gateway got this catalog entry from."""
        return str(self.data.get("source") or "")

    @property
    def description(self) -> str:
        return str(self.data.get("description") or "")

    @property
    def input_token_limit(self) -> Optional[int]:
        return self.data.get("inputTokenLimit")

    @property
    def output_token_limit(self) -> Optional[int]:
        return self.data.get("outputTokenLimit")

    @property
    def supported_endpoints(self) -> List[str]:
        return [str(e) for e in (self.data.get("supportedEndpoints") or [])]

    @property
    def api_base(self) -> Optional[str]:
        """Address this registry entry sends the request to."""
        value = self.params.get("api_base")
        return str(value) if value else None

    @property
    def api_key(self) -> str:
        """Key declared in the model registry.

        It can come as an environment reference; in that case there is no secret here
        and nothing to validate from the registry. The value is never projected.
        """
        value = self.params.get("api_key")
        return str(value) if value else ""

    @property
    def key_is_env_reference(self) -> bool:
        return self.api_key.startswith("os.environ/")

    @property
    def uses_named_credential(self) -> bool:
        return bool(self.params.get("litellm_credential_name"))

    @property
    def connection_name(self) -> Optional[str]:
        return self.connection.name if self.connection else None

    @property
    def health_status(self) -> str:
        # With no owning connection identified (static catalog of the gateway, or an
        # orphan of a removed connection) there is nothing to assert: saying "active"
        # would be making up a probe that never happened.
        return self.connection.health_status if self.connection else HEALTH_NOT_CHECKED

    @property
    def remaining_seconds(self) -> Optional[int]:
        return self.connection.remaining_seconds if self.connection else None

    @property
    def expiry_unreadable(self) -> bool:
        return bool(self.connection and self.connection.expiry_unreadable)

    @property
    def last_refresh_at(self) -> Optional[str]:
        return self.connection.last_refresh_at if self.connection else None

    def to_dict(self) -> Dict[str, Any]:
        """Explicit projection of the model. Booleans about the key, never the value."""
        return {
            "name": self.name,
            "provider": self.provider,
            "apiBase": self.api_base,
            "hasApiKey": bool(self.api_key),
            "keyIsEnvReference": self.key_is_env_reference,
            "usesNamedCredential": self.uses_named_credential,
        }


def group_connections(models: List[RegisteredModelRecord]) -> List[ConnectionRecord]:
    """Groups the registered models into the destinations they actually use.

    Some gateways keep the list of connections and some do not: they keep MODELS,
    and each model declares where it goes and with which credential. Without the
    list, the connection is what is left after grouping the models by destination
    -- each (provider, address) pair is a real endpoint, with one credential and a
    set of models served through it. This reading was chosen, and not "the gateway
    itself is the only connection", because the latter always says the same thing
    (one row, always healthy) and helps nobody find out which provider stopped.

    The output order is that of the first appearance of each destination, so that
    the table does not reorder between two loads when nothing changed in the
    gateway.
    """
    grouped: Dict[str, Dict[str, Any]] = {}
    for model in models:
        # Two stored credentials on one endpoint are two connections: one refused
        # key must not repaint the other's row.
        named = model.params.get("litellm_credential_name")
        key = f"{model.provider}|{model.api_base or ''}|{named or ''}"
        bucket = grouped.get(key)
        if bucket is None:
            bucket = {"provider": model.provider, "api_base": model.api_base,
                      "credential_name": None, "models": []}
            grouped[key] = bucket
        if bucket["credential_name"] is None and named:
            bucket["credential_name"] = str(named)
        bucket["models"].append(model)

    # The connection name is the label the operator recognizes: the credential name
    # when there is one; else the destination address, which is the only honest
    # identification; else the provider.
    return [
        ConnectionRecord(
            id=key,
            provider=bucket["provider"],
            name=(bucket["credential_name"] or bucket["api_base"]
                  or bucket["provider"] or "—"),
            data={
                "baseUrl": bucket["api_base"],
                "credentialName": bucket["credential_name"],
                "registeredModels": bucket["models"],
            },
        )
        for key, bucket in grouped.items()
    ]


def summarize(keys: List[VirtualKeyRecord],
              margin_seconds: int = EXPIRING_SOON_SECONDS) -> Dict[str, int]:
    """Count per state, for the dashboard header."""
    summary = {
        HEALTH_ACTIVE: 0,
        HEALTH_EXPIRING_SOON: 0,
        HEALTH_EXPIRED: 0,
        HEALTH_BLOCKED: 0,
        HEALTH_OVER_BUDGET: 0,
    }
    for key in keys:
        state = key.health(margin_seconds)
        summary[state] = summary.get(state, 0) + 1
    return summary
