"""Federated sign-in to the dashboard: OIDC and SAML2, ONE provider at a time.

The dashboard still has its usual door — local username and password, plus the
recovery credential. SSO is one MORE door, never the only one: if the identity
provider goes down, whoever has the local password gets in just the same, and
`SSO_DISABLED=1` turns it all off without touching the database.

Three drawers, separated by sensitivity:

1. **What is not a secret** goes into the preferences SQLite, with the `sso.`
   prefix — the same table where the language and the dashboard username already
   live.
2. **The OIDC client secret** goes into a 0600 file next to the recovery
   credential, NEVER into SQLite. Without a writable disk SSO does not turn on:
   turning it on with no secret would advertise a door that does not open.
3. **The environment wins**: `OIDC_CLIENT_SECRET` takes precedence over the file,
   and when it is in charge the screen locks the field, as it already does with
   `DASHBOARD_PASSWORD`.

Why not encrypt the secret in the database: reversible encryption needs a key,
and the key would sit in a file next to the database itself, on the same volume.
The attack model is identical to that of the plain 0600 file, at the cost of a
homemade AEAD — the image does not have `cryptography`. The real protection here
is the permission and the volume isolation; saying "encrypted at rest" with the
key next to it is theater.

About the `id_token` signature: it is NOT verified locally, and that is a choice,
not a shortcut. The token arrives over the direct channel between this process
and the `token_endpoint`, over TLS with a verified certificate and with the
client authenticated — the case OIDC Core 3.1.3.7, item 6, exempts from
verification. The alternative would require writing PKCS#1 v1.5 by hand, because
the standard library does not verify RSA and the image does not have
`cryptography`; it is precisely in the padding check that such implementations
fail silently, accepting a forged signature. In exchange, the `sub` is anchored
to the `userinfo_endpoint`, which only answers whoever presents the
`access_token` received in the same exchange.
"""

import base64
import hashlib
import hmac
import http.client
import json
import logging
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

from .i18n import DEFAULT_LANGUAGE, translate

# Discovery is the only step of the flow that talks to the provider with nobody
# waiting in front of the screen: when it fails, the button disappears from the
# sign-in screen and the reason reaches nowhere unless it is logged here.
_log = logging.getLogger(__name__)

# -- configuration keys ------------------------------------------------------
#
# `sso.` prefix in the SAME preferences database as the dashboard language and
# username. Nothing here is secret: public addresses and a list of who can sign
# in.
KEY_PROVIDER = "sso.enabled"
KEY_PASSWORD_ENABLED = "auth.password_enabled"
KEY_OIDC_ENABLED = "sso.oidc.enabled"
KEY_SAML_ENABLED = "sso.saml.enabled"
KEY_BASE_URL = "sso.base_url"
KEY_OIDC_ISSUER = "sso.oidc.issuer"
KEY_OIDC_CLIENT_ID = "sso.oidc.client_id"
KEY_OIDC_SCOPES = "sso.oidc.scopes"
KEY_SAML_IDP_ENTITY_ID = "sso.saml.idp_entity_id"
KEY_SAML_IDP_SSO_URL = "sso.saml.idp_sso_url"
KEY_SAML_IDP_CERT = "sso.saml.idp_cert"
KEY_ALLOWED_DOMAINS = "sso.allowed_domains"
KEY_ALLOWED_EMAILS = "sso.allowed_emails"
KEY_UPDATED_AT = "sso.updated_at"

SECRET_FILE = ".sso_client_secret"
# The names of the two environment variables. They are spelled out in full in
# `os.environ.get` just below, not through a constant: the guard that checks
# that `.env.example` documents everything the code reads scans the source for
# the literal, and a constant would blind it to exactly the variable that carries
# a secret. The repetition is deliberate, and the SSO test compares both forms.
SECRET_ENV_VAR = "OIDC_CLIENT_SECRET"
KILL_SWITCH_ENV_VAR = "SSO_DISABLED"

# The two timeouts of the flow, named.
# Scattered as `5.0` and `10.0` inside the calls, they are the first thing
# someone forgets to revisit — and a request with no limit hangs the thread that
# serves the dashboard until the provider returns something.
DISCOVERY_TIMEOUT = 5.0
TIMEOUT_TOKEN = 10.0

# The addresses that put no byte on the network.
# Declared as a set, not buried in the check, because this list defines the ONLY
# exception to mandatory HTTPS.
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}

DEFAULT_SCOPES = "openid email profile"

# Route paths. They live here so that configuration, screen and server never
# disagree about which callback URL is registered at the provider.
ROUTE_OIDC_START = "/sso/oidc/start"
ROUTE_OIDC_CALLBACK = "/sso/oidc/callback"
ROUTE_SAML_START = "/sso/saml/start"
ROUTE_SAML_ACS = "/sso/saml/acs"
ROUTE_SAML_METADATA = "/sso/saml/metadata"

# Clock skew for `iat`. A container with the wrong time breaks the whole flow,
# and the symptom looks like "SSO is broken" instead of "wrong clock".
CLOCK_SKEW = 300

# Discovery: one read per hour, per process. The FAILURE is cached too, for one
# minute: the sign-in screen asks the issuer to know whether to draw the button,
# and without this short negative entry every load of the screen with the
# provider down would pay the whole timeout -- the page that has to stay up when
# the provider goes down would be the first to stop.
DISCOVERY_TTL = 3600
DISCOVERY_FAILURE_TTL = 60

# SAML pending set: ten minutes and a hard cap. `/sso/saml/start` is public, and
# server state created by a public route with no cap is unlimited memory use one
# `while true` loop away.
PENDING_TTL = 600
PENDING_LIMIT = 500

_lock = threading.Lock()
_discoveries: Dict[str, Tuple[float, Optional[dict]]] = {}
_pending: Dict[str, float] = {}
_consumed_assertions: Dict[str, float] = {}


class SSOFailure(Exception):
    """Failure of any step of the federated flow.

    The reason stays HERE, for the internal log. The screen always gets the same
    generic message: telling "state swapped" apart from "email not on the list" tells
    the attacker at which point of the flow they stopped.

    The reason is also kept in `detail`, not only in the exception text: whoever
    writes the log asks for `error.detail` without depending on `str(error)`, whose
    form changes the day someone adds an argument to the exception.
    """

    # `detail` is positional only, so a catalog placeholder may carry the same name.
    def __init__(self, detail: str, /, key: str = "", **params: Any):
        super().__init__(detail)
        self.detail = detail
        # Catalog key and placeholders, for the reasons "Test connection" shows on screen.
        self.key = key
        self.params = params


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

def disabled_by_environment() -> bool:
    """`SSO_DISABLED=1` wins over the database, without touching SQLite.

    It is the kill switch: when the provider goes down and the dashboard sits behind
    a tunnel, starting the container with the variable brings back the local form.
    The default is "0" on purpose -- the config `_flag` helper assumes "1", and
    using it here would disable SSO on every install.
    """
    return os.environ.get("SSO_DISABLED", "0").strip().lower() in (
        "1", "true", "yes", "on", "sim",
    )


def secret_from_environment() -> str:
    return os.environ.get("OIDC_CLIENT_SECRET", "").strip()


def _read_secret_value(path: str) -> Tuple[str, bool]:
    """Returns (secret, came_from_environment). Environment first, then the file.

    This function, never the public name below, is what the rest of the module
    calls. At the end of the file each dashboard wires its routes into the module,
    and there `read_secret` may have another signature -- that of a caller that still
    passes the DIRECTORY instead of the path. Calling the public name from here would
    make the core see the version of whoever wired it last.
    """
    secret_from_env = secret_from_environment()
    if secret_from_env:
        return secret_from_env, True
    if path and os.path.isdir(path):
        path = os.path.join(path, SECRET_FILE)
    if path and os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as file_path:
                return file_path.read().strip(), False
        except OSError:
            # No read means "there is no secret": SSO does not turn on, and the
            # local form stays up.
            return "", False
    return "", False


def read_secret(path: str) -> Tuple[str, bool]:
    """Same as `_read_secret_value`. This is the name the routes call."""
    return _read_secret_value(path)


def write_secret(path: str, value: str) -> bool:
    """Writes the secret with mode 0600, like the recovery credential."""
    if not path:
        return False
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        # 0600: only the process owner reads the client secret.
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as file_path:
            file_path.write(value)
        return True
    except OSError:
        # Without a writable disk SSO does NOT turn on. Turning it on with no secret
        # would draw a button on the sign-in screen that never opens.
        return False


def delete_secret(path: str) -> None:
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def split_list(value: str) -> Tuple[str, ...]:
    """Splits a comma-separated list, lowercased and without empty items.

    A leading `@` is dropped: whoever registers a domain often types
    `@company.com`, and an entry that never matches is worse than an error -- it
    turns SSO on with a list that authorizes nobody and does not say why.
    """
    return tuple(
        part.strip().lower().lstrip("@") for part in (value or "").split(",")
        if part.strip()
    )


@dataclass
class SSOConfig:
    """What the dashboard knows about the provider. No secret lives here."""

    provider: str = ""
    oidc_enabled: bool = False
    saml_enabled: bool = False
    password_enabled: bool = True
    base_url: str = ""
    issuer: str = ""
    client_id: str = ""
    scopes: str = DEFAULT_SCOPES
    idp_entity_id: str = ""
    idp_sso_url: str = ""
    idp_cert: str = ""
    domains: Tuple[str, ...] = ()
    emails: Tuple[str, ...] = ()
    updated_at: str = ""
    has_secret: bool = False
    secret_is_from_env: bool = False
    disabled_in_env: bool = False

    # -- state --------------------------------------------------------------

    def has_allowlist(self) -> bool:
        """An empty allowlist means every account at the provider would get in."""
        return bool(self.domains or self.emails)

    def oidc_is_on(self) -> bool:
        if self.disabled_in_env:
            return False
        if not self.provider or self.provider in ("0", "none", "off", "false", "disabled"):
            return False
        if not self.oidc_enabled and self.provider not in ("oidc", "both", "all"):
            return False
        if not self.base_url or not self.has_allowlist():
            return False
        return bool(self.issuer and self.client_id and self.has_secret)

    def saml_is_on(self) -> bool:
        if self.disabled_in_env:
            return False
        if not self.provider or self.provider in ("0", "none", "off", "false", "disabled"):
            return False
        if not self.saml_enabled and self.provider not in ("saml", "both", "all"):
            return False
        if not self.base_url or not self.has_allowlist():
            return False
        return bool(
            self.idp_entity_id
            and self.idp_sso_url
            and self.idp_cert
            and saml_available()
        )

    def is_on(self) -> bool:
        """Turns on only with COMPLETE configuration. Half a configuration stays off."""
        return self.oidc_is_on() or self.saml_is_on()

    def password_is_on(self) -> bool:
        """The local password can always be used if SSO is disabled by the environment
        or if no federated provider is active (safeguard against lockout)."""
        if self.disabled_in_env:
            return True
        if not self.is_on():
            return True
        return self.password_enabled

    # -- addresses ----------------------------------------------------------
    #
    # ALL of them derive from `base_url`, never from the `Host` header. The client
    # chooses Host, and deriving the callback URL from it is the definition of an
    # open redirect_uri: the attacker decides where the `code` is delivered.

    def callback_url(self) -> str:
        return self.base_url.rstrip("/") + ROUTE_OIDC_CALLBACK

    def acs_url(self) -> str:
        return self.base_url.rstrip("/") + ROUTE_SAML_ACS

    def entity_id(self) -> str:
        return self.base_url.rstrip("/") + ROUTE_SAML_METADATA

    def entry_route(self) -> str:
        if self.oidc_is_on():
            return ROUTE_OIDC_START
        return ROUTE_SAML_START if self.saml_is_on() else ROUTE_OIDC_START

    def oidc_name(self) -> str:
        if not self.issuer:
            return "OIDC"
        target = urllib.parse.urlsplit(self.issuer)
        return target.hostname or self.issuer

    def saml_name(self) -> str:
        origin = self.idp_sso_url or self.idp_entity_id
        if not origin:
            return "SAML 2.0"
        target = urllib.parse.urlsplit(origin)
        return target.hostname or origin

    def provider_name(self) -> str:
        """What the sign-in screen button calls the provider."""
        if self.oidc_is_on():
            return self.oidc_name()
        if self.saml_is_on():
            return self.saml_name()
        origin = self.issuer or self.idp_sso_url or self.idp_entity_id
        target = urllib.parse.urlsplit(origin or "")
        return target.hostname or (origin or "")


def load(prefs_path: str, secret_path: str) -> SSOConfig:
    """Reads the configuration from the preferences database and the secret state."""
    from .prefs import get_preference

    def read(key: str, default: str = "") -> str:
        return (get_preference(prefs_path, key, default) or "").strip()

    secret, secret_from_env = _read_secret_value(secret_path)
    prov = read(KEY_PROVIDER).lower()
    if prov in ("", "0", "none", "off", "false", "disabled"):
        oidc_on = False
        saml_on = False
    else:
        oidc_on = read(KEY_OIDC_ENABLED, "1" if prov in ("oidc", "both", "all") else "0") == "1"
        saml_on = read(KEY_SAML_ENABLED, "1" if prov in ("saml", "both", "all") else "0") == "1"
    password_on = read(KEY_PASSWORD_ENABLED, "1") != "0"

    return SSOConfig(
        provider=prov,
        oidc_enabled=oidc_on,
        saml_enabled=saml_on,
        password_enabled=password_on,
        base_url=read(KEY_BASE_URL),
        issuer=read(KEY_OIDC_ISSUER).rstrip("/"),
        client_id=read(KEY_OIDC_CLIENT_ID),
        scopes=read(KEY_OIDC_SCOPES) or DEFAULT_SCOPES,
        idp_entity_id=read(KEY_SAML_IDP_ENTITY_ID),
        idp_sso_url=read(KEY_SAML_IDP_SSO_URL),
        idp_cert=read(KEY_SAML_IDP_CERT),
        domains=split_list(read(KEY_ALLOWED_DOMAINS)),
        emails=split_list(read(KEY_ALLOWED_EMAILS)),
        updated_at=read(KEY_UPDATED_AT),
        has_secret=bool(secret),
        secret_is_from_env=secret_from_env,
        disabled_in_env=disabled_by_environment(),
    )


def save(prefs_path: str, fields: Dict[str, str]) -> bool:
    """Writes the given `sso.*` keys together. Returns False if the disk refuses."""
    from .prefs import set_preferences

    moment = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return set_preferences(prefs_path, {**fields, KEY_UPDATED_AT: moment})


def email_allowed(email: str, config: Any) -> bool:
    """MANDATORY allowlist: exact email, or whole domain.

    Without it, "sign in with Google" means every Google account on the planet gets
    into the dashboard. So an empty list is not "no filter": it is the dashboard
    refusing to turn SSO on.
    """
    if isinstance(config, dict):
        config = _config_from(config)
    target = (email or "").strip().lower()
    if not target or "@" not in target or not config.has_allowlist():
        return False
    if target in config.emails:
        return True
    return target.rsplit("@", 1)[1] in config.domains


# How the name of someone who came in through the provider is stored in the cookie.
FEDERATED_SESSION_PREFIX = "sso:"


def federated_session_still_valid(user: str, config: Any) -> bool:
    """Whoever came in through the provider stays in only while they still could.

    The cookie is signed and valid for hours. Without this check on every request,
    removing someone from the allowlist or disabling federated sign-in only counted
    for the next sign-in: the cookie already issued kept opening the dashboard.

    A local session (without the prefix, or with something after it that is not an
    email) is none of this function's business: returns True.
    """
    name = str(user or "")
    if not name.startswith(FEDERATED_SESSION_PREFIX):
        return True
    email = name[len(FEDERATED_SESSION_PREFIX):]
    if "@" not in email:
        return True
    if config is None:
        return False
    if isinstance(config, dict):
        config = _config_from(config)
    return bool(config.is_on()) and email_allowed(email, config)


# ---------------------------------------------------------------------------
# Transport
# ---------------------------------------------------------------------------

def _secure_transport(url: str) -> bool:
    """HTTPS always, with loopback as the only exception.

    The TLS context is the library default, which VERIFIES the certificate. The
    loopback exception exists because a test provider on `127.0.0.1` never puts a
    byte on the network — and that is how the suite exercises the whole flow without
    depending on the internet.
    """
    parts = urllib.parse.urlsplit(url or "")
    if parts.scheme == "https":
        return True
    return parts.scheme == "http" and parts.hostname in LOOPBACK_HOSTS


def _is_loopback(url: str) -> bool:
    return urllib.parse.urlsplit(url or "").hostname in LOOPBACK_HOSTS


class _ContainedRedirect(urllib.request.HTTPRedirectHandler):
    """Follows a 3xx only when that hands nothing to anyone.

    `urllib` resends the headers to the target of a redirect, `Authorization`
    included: following with the client secret or the access_token would hand the
    credential to the host the response pointed at. And a target without TLS would
    drop the guarantee `_secure_transport` checked only on the first address. And an
    outside provider does not get to send the dashboard to whatever listens on the
    dashboard's loopback. In all these cases the 3xx comes back as an error.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if req.data is not None or req.has_header("Authorization"):
            return None
        if not _secure_transport(newurl):
            return None
        if _is_loopback(newurl) and not _is_loopback(req.full_url):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


# What `_http_request` sends with: same as `urlopen`, with redirects contained.
_OPENER = urllib.request.build_opener(_ContainedRedirect).open


def _http_request(url: str, data: Optional[bytes] = None,
           headers: Optional[Dict[str, str]] = None,
           timeout: float = TIMEOUT_TOKEN) -> dict:
    """An HTTP call that returns JSON, or raises SSOFailure."""
    if not _secure_transport(url):
        raise SSOFailure(f"address without TLS outside loopback: {url}")
    request = urllib.request.Request(url, data=data, headers=headers or {})
    try:
        with _OPENER(request, timeout=timeout) as response:
            body = response.read()
    except urllib.error.HTTPError as error:
        try:
            error.close()
        except Exception:
            pass
        if 300 <= error.code < 400:
            raise SSOFailure(
                f"the provider redirected (HTTP {error.code}) and the redirect was not followed",
                key="sso.test_provider_redirected", code=error.code,
            ) from error
        raise SSOFailure(f"failed to talk to the provider: {error}",
                         key="sso.test_provider_unreachable", detail=str(error)) from error
    except (urllib.error.URLError, OSError) as error:
        raise SSOFailure(f"failed to talk to the provider: {error}",
                         key="sso.test_provider_unreachable", detail=str(error)) from error
    except http.client.HTTPException as error:
        # A status line that is not HTTP, or a body cut off before the end: without
        # this the return from the provider died in a traceback, and the person saw the
        # connection drop instead of the failure page. Only the type: the text is what
        # the other side sent.
        raise SSOFailure(
            f"the provider answered something that is not HTTP ({type(error).__name__})",
            key="sso.test_provider_not_http", kind=type(error).__name__,
        ) from error
    except ValueError as error:
        # Only the type. This error arises before the network, while building the
        # request, and its text quotes the rejected header: the whole `Authorization`,
        # with the access_token, ended up in the `[SSO]` log line.
        raise SSOFailure(
            f"failed to talk to the provider: request not built ({type(error).__name__})",
            key="sso.test_provider_bad_request", kind=type(error).__name__,
        ) from error
    try:
        document = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as error:
        raise SSOFailure("the provider answered something that is not JSON",
                         key="sso.test_provider_not_json") from error
    if not isinstance(document, dict):
        raise SSOFailure("the provider answered JSON that is not an object",
                         key="sso.test_provider_not_object")
    return document


def discover(issuer: str, now: Optional[float] = None) -> dict:
    """Issuer discovery document, cached for one hour per process.

    Raises SSOFailure for any reason -- including one that just happened: the failure
    is remembered for one minute, and within that window the answer comes from here
    without putting a byte on the network.
    """
    issuer = (issuer or "").rstrip("/")
    if not issuer:
        raise SSOFailure("issuer not configured")
    if not _secure_transport(issuer):
        raise SSOFailure("issuer without TLS outside loopback")
    now = now if now is not None else time.time()
    with _lock:
        stored = _discoveries.get(issuer)
        if stored and stored[0] > now:
            if stored[1] is None:
                raise SSOFailure("discovery failed a moment ago and the failure is still cached")
            return stored[1]

    try:
        document = _http_request(
            issuer + "/.well-known/openid-configuration", timeout=DISCOVERY_TIMEOUT
        )

        # Defense against mix-up: the document must declare itself as coming from the
        # SAME issuer configured here. Without this check, a hostile provider answering
        # at the configured address can pose as another one.
        if str(document.get("issuer", "")).rstrip("/") != issuer:
            raise SSOFailure("the discovery document declares another issuer",
                             key="sso.test_document_other_issuer")
        for field_name in ("authorization_endpoint", "token_endpoint", "userinfo_endpoint"):
            target = str(document.get(field_name) or "")
            if not target:
                raise SSOFailure(f"the discovery document has no {field_name}",
                                 key="sso.test_endpoint_missing", endpoint=field_name)
            # The address is refused HERE, not only when it is used: a document that points
            # the token_endpoint at `http://` is worthless as a whole, and keeping it would
            # mean repeating the refusal at every step.
            if not _secure_transport(target):
                raise SSOFailure(f"{field_name} in the discovery document has no TLS",
                                 key="sso.test_endpoint_insecure", endpoint=field_name)
    except Exception as error:
        _log.warning("SSO: issuer discovery failed (%s)", error)
        with _lock:
            _discoveries[issuer] = (now + DISCOVERY_FAILURE_TTL, None)
        if isinstance(error, SSOFailure):
            raise
        raise SSOFailure(f"discovery failed: {type(error).__name__}",
                         key="sso.test_discovery_error", kind=type(error).__name__) from error

    with _lock:
        _discoveries[issuer] = (now + DISCOVERY_TTL, document)
    return document


def forget_discoveries() -> None:
    """Clears the cache. Exists for the suite, and for a future reload."""
    with _lock:
        _discoveries.clear()


# ---------------------------------------------------------------------------
# OIDC
# ---------------------------------------------------------------------------

def new_flow_secret() -> str:
    return secrets.token_urlsafe(32)


def new_verifier() -> str:
    return secrets.token_urlsafe(64)


def challenge_for(verifier: str) -> str:
    """PKCE S256, unpadded base64url.

    **Always** S256, never "plain": the dashboard runs over HTTP on loopback, the
    `code` goes through the address bar and stays in history. State and nonce alone
    do not protect against an intercepted code, and the decision does not change with
    the environment -- behind an HTTPS tunnel the risk drops, but S256 costs nothing.
    """
    digest = hashlib.sha256((verifier or "").encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def authorization_params(config: SSOConfig, state: str, nonce: str,
                              challenge: str) -> Dict[str, str]:
    """The outbound request fields, separate from how they become an address.

    Whoever already computed the PKCE challenge builds the URL with these fields
    without redoing the math, and the list of fields still exists in one place only.
    """
    return {
        "response_type": "code",
        "client_id": config.client_id,
        "redirect_uri": config.callback_url(),
        "scope": config.scopes or DEFAULT_SCOPES,
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        # Pick the account explicitly: without this, someone already signed in at the
        # provider with ANOTHER account gets in with it without seeing which one it is.
        "prompt": "select_account",
    }


def authorization_url(document: dict, config: SSOConfig,
                       state: str, nonce: str, verifier: str) -> str:
    """Address the browser is sent to, with PKCE already in it."""
    target = str(document.get("authorization_endpoint") or "")
    separator = "&" if "?" in target else "?"
    return target + separator + urllib.parse.urlencode(
        authorization_params(config, state, nonce, challenge_for(verifier))
    )


def exchange_code(document: dict, config: SSOConfig, secret: str,
                 code: str, verifier: str) -> dict:
    """Exchanges the `code` for tokens, authenticating with client_secret_basic."""
    body = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "code": code,
        # The SAME address sent on the way out, and always the one from configuration.
        "redirect_uri": config.callback_url(),
        "code_verifier": verifier,
    }).encode("utf-8")
    credential = "{}:{}".format(
        urllib.parse.quote(config.client_id, safe=""),
        urllib.parse.quote(secret, safe=""),
    )
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Accept": "application/json",
        "Authorization": "Basic " + base64.b64encode(credential.encode("utf-8")).decode("ascii"),
    }
    response = _http_request(str(document.get("token_endpoint") or ""), body, headers)
    if response.get("error"):
        raise SSOFailure("the provider refused the code exchange")
    if not response.get("id_token") or not response.get("access_token"):
        raise SSOFailure("the code exchange did not return both tokens")
    return response


def decode_payload(id_token: str) -> dict:
    """Reads the `id_token` body without verifying the signature -- see module top."""
    parts = (id_token or "").split(".")
    if len(parts) != 3:
        raise SSOFailure("malformed id_token")
    body = parts[1]
    # A JWT's base64url comes unpadded; without this, decoding raises.
    body += "=" * (-len(body) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(body.encode("ascii")).decode("utf-8"))
    except (ValueError, UnicodeDecodeError, TypeError) as error:
        raise SSOFailure("id_token with an unreadable body") from error


def same_text(a: str, b: str) -> bool:
    """Constant-time comparison that accepts any text.

    `hmac.compare_digest` raises TypeError on a non-ASCII `str`, and the caller
    chooses the query `state` -- comparing bytes keeps a hostile value from becoming
    a 500 error.
    """
    return hmac.compare_digest(str(a or "").encode("utf-8"), str(b or "").encode("utf-8"))


def verify_id_token(payload: dict, config: SSOConfig, nonce: str,
                     now: Optional[float] = None) -> None:
    """Closed list of checks. Raises SSOFailure on the first one that fails."""
    now = now if now is not None else time.time()

    if str(payload.get("iss", "")).rstrip("/") != config.issuer:
        raise SSOFailure("id_token iss differs from the configured issuer")

    audience = payload.get("aud")
    audiences = audience if isinstance(audience, list) else [audience]
    if config.client_id not in [str(item) for item in audiences if item is not None]:
        raise SSOFailure("id_token aud does not contain the client_id")
    if len(audiences) > 1 and str(payload.get("azp", "")) != config.client_id:
        raise SSOFailure("id_token with several audiences and an azp that is not ours")

    try:
        expires = float(payload.get("exp"))
        issued_at = float(payload.get("iat"))
    except (TypeError, ValueError) as error:
        raise SSOFailure("id_token without a usable exp/iat") from error
    if expires <= now:
        raise SSOFailure("id_token expired")
    if abs(now - issued_at) > CLOCK_SKEW:
        raise SSOFailure("iat outside the clock skew tolerance: check the container clock")

    if not same_text(str(payload.get("nonce", "")), nonce):
        raise SSOFailure("id_token nonce differs from the one sent from here")


_consumed_states: Dict[str, float] = {}


def state_already_used(state: str, now: Optional[float] = None) -> bool:
    """Single use of the outbound state. Returns True if it had ALREADY been spent.

    Deleting the cookie on the way back is not enough: whoever kept the value can
    present it again. The `code` also dies on the first exchange -- but that depends
    on the provider, and control over who gets into this dashboard has to be ours.
    """
    now = now if now is not None else time.time()
    with _lock:
        _purge_expired(now)
        if state in _consumed_states:
            return True
        _consumed_states[state] = now
        return False


def fetch_userinfo(document: dict, access_token: str) -> dict:
    """Anchors the `sub`: userinfo only answers whoever holds the access_token."""
    return _http_request(
        str(document.get("userinfo_endpoint") or ""),
        headers={"Authorization": "Bearer " + str(access_token or ""),
                    "Accept": "application/json"},
    )


def _sub_identifies(value: object) -> bool:
    """A `sub` that points at someone: text with something in it, or a number.

    `false`, an empty list or only spaces passed as "present" and matched the same
    value on the other side, just like the empty string that was already refused.
    """
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    return isinstance(value, str) and bool(value.strip())


def email_from_userinfo(userinfo: dict, payload: dict) -> str:
    """Checks the binding and returns the verified email, or raises."""
    # OIDC Core 5.3.2: the userinfo `sub` MUST be the same as the id_token's.
    # Missing in both, "equal" binds nothing: empty matched empty.
    token_sub = payload.get("sub")
    userinfo_sub = userinfo.get("sub")
    if not _sub_identifies(token_sub) or not _sub_identifies(userinfo_sub):
        raise SSOFailure("the provider did not return sub in both the id_token and userinfo")
    if not same_text(str(userinfo_sub), str(token_sub)):
        raise SSOFailure("userinfo sub differs from the id_token sub")
    verified = userinfo.get("email_verified")
    if verified is None:
        verified = payload.get("email_verified")
    # Without this check, any account with an unconfirmed email at the provider
    # would get through the domain allowlist.
    if verified is not True and str(verified).lower() != "true":
        raise SSOFailure("the provider does not assert that the email was verified")
    email = str(userinfo.get("email") or payload.get("email") or "").strip().lower()
    if not email:
        raise SSOFailure("the provider returned no email")
    return email


# ---------------------------------------------------------------------------
# SAML2 -- what is OURS
# ---------------------------------------------------------------------------
#
# XML signature validation belongs to the library (`python3-saml`), imported
# lazily. What is not the library's, and so lives here: the set of pending
# requests (which is what gives `InResponseTo` any meaning) and the replay cache
# of the assertion ID -- the library does NOT keep consumed IDs.

_saml_available: Optional[bool] = None


def saml_available() -> bool:
    """Is the SAML library installed in this image?

    Lazy import, with the result cached: whoever only wants OIDC loads nothing, and
    the SAML tab on the screen shows up disabled with the translated message instead
    of the dashboard breaking.
    """
    global _saml_available
    if _saml_available is None:
        try:
            import onelogin.saml2.auth  # noqa: F401
            _saml_available = True
        except Exception:
            _saml_available = False
    return _saml_available


def _purge_expired(now: float) -> None:
    """Drops what left the window, so memory does not grow without limit."""
    for stored in (_pending, _consumed_assertions, _consumed_states):
        for identifier in list(stored):
            if now - stored[identifier] > PENDING_TTL:
                stored.pop(identifier, None)


def new_request_id() -> str:
    """AuthnRequest ID. Starts with "_" because xs:ID does not accept a leading digit."""
    return "_" + secrets.token_hex(16)


def register_pending(identifier: str, now: Optional[float] = None) -> None:
    """Records an AuthnRequest awaiting a response, with a hard memory cap."""
    now = now if now is not None else time.time()
    with _lock:
        _purge_expired(now)
        if len(_pending) >= PENDING_LIMIT:
            # Drops the oldest: the route is public, and without a cap it becomes
            # unlimited memory use.
            oldest = min(_pending, key=_pending.get)
            _pending.pop(oldest, None)
        _pending[identifier] = now


def consume_pending(identifier: str, now: Optional[float] = None) -> bool:
    """Single use: the same response does not count twice."""
    now = now if now is not None else time.time()
    if not identifier:
        return False
    with _lock:
        _purge_expired(now)
        return _pending.pop(identifier, None) is not None


def assertion_already_used(identifier: str, now: Optional[float] = None) -> bool:
    """Replay cache: within the validity window, an ID counts only once."""
    now = now if now is not None else time.time()
    with _lock:
        _purge_expired(now)
        if identifier in _consumed_assertions:
            return True
        _consumed_assertions[identifier] = now
        return False


def forget_flow_state() -> None:
    """Clears pending requests, replays and spent states. Exists for the suite."""
    with _lock:
        _pending.clear()
        _consumed_assertions.clear()
        _consumed_states.clear()


# InResponseTo of the root element. Used ONLY to find which of our AuthnRequests
# is being answered; the library is what really checks the value, against the
# `request_id` we pass, and over signed content.
_RX_IN_RESPONSE_TO = re.compile(r'InResponseTo="([^"]+)"')


def in_response_to(saml_response: str) -> str:
    """Reads InResponseTo from the response. A response without it is REFUSED.

    A response without `InResponseTo` is the IdP-initiated flow, and that is the
    classic login CSRF vector in SAML: the attacker hands the victim's browser a
    legitimate assertion for the attacker's OWN account.
    """
    try:
        raw_bytes = base64.b64decode(saml_response or "", validate=False)
    except Exception as error:
        raise SSOFailure("SAMLResponse is not base64") from error
    match = _RX_IN_RESPONSE_TO.search(raw_bytes.decode("utf-8", "replace"))
    if not match:
        raise SSOFailure("a response without InResponseTo (IdP-initiated) is refused")
    return match.group(1)


def _attribute(value: str) -> str:
    """Escapes a value so it fits in an XML attribute."""
    return (
        str(value or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def build_authn_request(config: Any, identifier: str,
                        now: Optional[float] = None) -> str:
    """Minimal AuthnRequest, NOT signed.

    Signing would require an SP private key -- one more secret, one more 0600 file --
    and almost no IdP requires it. If the customer's does, that is the next version,
    with the key following the same rule as the OIDC secret.
    """
    if isinstance(config, dict):
        config = _config_from(config)
    now = now if now is not None else time.time()
    instant = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return (
        '<samlp:AuthnRequest xmlns:samlp="urn:oasis:names:tc:SAML:2.0:protocol"'
        ' xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion"'
        f' ID="{_attribute(identifier)}" Version="2.0"'
        f' IssueInstant="{instant}"'
        f' Destination="{_attribute(config.idp_sso_url)}"'
        f' AssertionConsumerServiceURL="{_attribute(config.acs_url())}"'
        ' ProtocolBinding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST">'
        f'<saml:Issuer>{_attribute(config.entity_id())}</saml:Issuer>'
        '</samlp:AuthnRequest>'
    )


def saml_redirect_url(config: Any, xml: str) -> str:
    """HTTP-Redirect binding: raw deflate, base64 and query string.

    Not the HTTP-POST binding because a `<form action="https://idp/...">` would hit
    the dashboard's CSP, which declares `form-action 'self'` -- the browser blocks
    the submission and nothing on the screen explains why.
    """
    if isinstance(config, dict):
        config = _config_from(config)
    compressor = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
    raw_bytes = compressor.compress(xml.encode("utf-8")) + compressor.flush()
    param = base64.b64encode(raw_bytes).decode("ascii")
    separator = "&" if "?" in config.idp_sso_url else "?"
    return config.idp_sso_url + separator + urllib.parse.urlencode({"SAMLRequest": param})


def library_settings(config: Any) -> dict:
    """`python3-saml` settings, with the dangerous defaults overridden.

    By default the library builds the ACS URL from the request's `http_host`/`https`
    and compares `Destination` with it -- exactly the door we closed in OIDC. Here
    everything comes from `sso.base_url`.
    """
    if isinstance(config, dict):
        config = _config_from(config)
    return {
        "strict": True,
        "debug": False,
        "sp": {
            "entityId": config.entity_id(),
            "assertionConsumerService": {
                "url": config.acs_url(),
                "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST",
            },
            "NameIDFormat": "urn:oasis:names:tc:SAML:2.0:nameid-format:emailAddress",
        },
        "idp": {
            "entityId": config.idp_entity_id,
            "singleSignOnService": {
                "url": config.idp_sso_url,
                "binding": "urn:oasis:names:tc:SAML:2.0:bindings:HTTP-Redirect",
            },
            "x509cert": config.idp_cert,
        },
        "security": {
            "wantAssertionsSigned": True,
            "wantMessagesSigned": True,
            "rejectUnsolicitedResponsesWithInResponseTo": True,
            "wantNameId": True,
            # The dashboard identifies by the NameID in email format, and many providers
            # send only that. The library's default is to require an attribute block,
            # which would refuse perfectly valid assertions -- and the next temptation
            # would be to relax something that matters.
            "wantAttributeStatement": False,
            "authnRequestsSigned": False,
            "wantAssertionsEncrypted": False,
            "requestedAuthnContext": False,
        },
    }


def request_data(config: Any, post: Dict[str, str]) -> dict:
    """The dictionary the library reads in place of the request.

    WE build it from `sso.base_url`: no request header goes in here, which is what
    keeps the client from choosing the accepted `Destination`.
    """
    if isinstance(config, dict):
        config = _config_from(config)
    parts = urllib.parse.urlsplit(config.base_url)
    # The port travels INSIDE `http_host`, not in a field of its own. The separate
    # field is obsolete in the library, and filling it with an empty value -- which
    # happens when `base_url` declares no port -- made the library build
    # "https://dashboard.example.com:/sso/saml/acs", with a colon and no number,
    # and refuse the correct assertion saying the destination did not match.
    # Found on the test bench, with a really signed assertion.
    return {
        "https": "on" if parts.scheme == "https" else "off",
        "http_host": parts.netloc,
        "script_name": urllib.parse.urlsplit(config.acs_url()).path,
        "get_data": {},
        "post_data": dict(post or {}),
    }


def process_saml_response(config: Any, saml_response: str,
                           pending_id: str, now: Optional[float] = None) -> str:
    """Validates the IdP response and returns the email. Raises SSOFailure on any failure.

    The signature, the `Audience`, the time windows, the `Destination` and the
    `InResponseTo` are checked by the library -- that is what it exists for, and why
    it is a dependency: defending against XML Signature Wrapping requires tying the
    signature reference to the element actually read, which cannot be done with
    regex or with `xml.etree`.
    """
    if isinstance(config, dict):
        config = _config_from(config)
    if not saml_available():
        raise SSOFailure("SAML2 is not available in this image")
    from onelogin.saml2.auth import OneLogin_Saml2_Auth  # lazy import

    try:
        saml_auth = OneLogin_Saml2_Auth(
            request_data(config, {"SAMLResponse": saml_response}),
            library_settings(config),
        )
        # `request_id` is what ties OUR set of pending requests to the library's
        # validation: without it, `InResponseTo` is checked against nothing.
        saml_auth.process_response(request_id=pending_id)
    except Exception as error:
        # Malformed XML, a DTD or an encrypted assertion raise instead of being
        # reported through `get_errors`. Only the type: the text quotes the response.
        raise SSOFailure(
            f"could not process the SAML response ({type(error).__name__})"
        ) from None
    errors = saml_auth.get_errors()
    if errors or not saml_auth.is_authenticated():
        # The library's detailed reason goes along: it names WHICH condition failed
        # (time limit, audience, destination, signature) and is what makes the internal
        # log useful. It carries no credential -- the assertion itself never goes in.
        raise SSOFailure(
            "the library refused the assertion: "
            + ", ".join(errors)
            + " (" + str(saml_auth.get_last_error_reason() or "no detail") + ")"
        )

    # Replay within the validity window: the library does NOT keep consumed IDs,
    # so this control is ours.
    identifier = saml_auth.get_last_assertion_id()
    if identifier and assertion_already_used(identifier, now):
        raise SSOFailure("assertion replayed within the validity window")

    email = str(saml_auth.get_nameid() or "").strip().lower()
    if "@" not in email:
        attributes = saml_auth.get_attributes() or {}
        for name in ("email", "mail", "urn:oid:0.9.2342.19200300.100.1.3",
                     "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress"):
            values = attributes.get(name) or []
            if values:
                email = str(values[0]).strip().lower()
                break
    if "@" not in email:
        raise SSOFailure("the assertion carries no email")
    return email


def sp_metadata(config: Any) -> str:
    """Metadata XML the operator hands to the IdP.

    Served only WITH a session: there is no hurry to publish it without sign-in, and
    every extra public route is extra surface.
    """
    if isinstance(config, dict):
        config = _config_from(config)
    if not saml_available():
        raise SSOFailure("SAML2 is not available in this image")
    from onelogin.saml2.settings import OneLogin_Saml2_Settings  # lazy import

    saml_settings = OneLogin_Saml2_Settings(library_settings(config), sp_validation_only=True)
    metadata = saml_settings.get_sp_metadata()
    # The library returns `bytes` when the SP has a certificate and `str` when it
    # does not -- and ours does not, because the AuthnRequest is not signed in this
    # version. Handling both cases keeps an AttributeError from bubbling up to the
    # handler, where nothing would catch it.
    if isinstance(metadata, bytes):
        return metadata.decode("utf-8")
    return str(metadata)


# ---------------------------------------------------------------------------
# Connection Tests (OIDC and SAML2)
# ---------------------------------------------------------------------------

def check_oidc_connection(issuer: str, client_id: str = "", client_secret: str = "",
                        base_url: str = "", lang: str = DEFAULT_LANGUAGE) -> Tuple[bool, str]:
    """Tests the connection to the OIDC provider by fetching the discovery document."""
    issuer = (issuer or "").strip().rstrip("/")
    if not issuer:
        return False, translate("sso.test_issuer_missing", lang)
    parts = urllib.parse.urlsplit(issuer)
    if parts.query or parts.fragment or not parts.netloc:
        return False, translate("sso.test_issuer_invalid", lang)
    if not _secure_transport(issuer):
        return False, translate("sso.test_issuer_insecure", lang)
    clear_discovery_cache()
    try:
        doc = discover(issuer)
    except Exception as e:
        key = getattr(e, "key", "")
        detail = translate(key, lang, **e.params) if key else str(e)
        return False, translate("sso.test_discovery_failed", lang, detail=detail)

    if str(doc.get("issuer", "")).rstrip("/") != issuer:
        return False, translate("sso.test_issuer_mismatch", lang,
                                found=doc.get("issuer"), expected=issuer)

    for endpoint in ("authorization_endpoint", "token_endpoint", "userinfo_endpoint"):
        val = str(doc.get(endpoint) or "")
        if not val:
            return False, translate("sso.test_endpoint_missing", lang, endpoint=endpoint)
        if not _secure_transport(val):
            return False, translate("sso.test_endpoint_insecure", lang, endpoint=endpoint)

    return True, translate("sso.test_oidc_ok", lang)


def check_saml_connection(idp_entity_id: str, idp_sso_url: str, idp_cert: str,
                        base_url: str = "", lang: str = DEFAULT_LANGUAGE) -> Tuple[bool, str]:
    """Tests the SAML2 IdP configuration and the SP metadata generation."""
    idp_entity_id = (idp_entity_id or "").strip()
    idp_sso_url = (idp_sso_url or "").strip()
    idp_cert = (idp_cert or "").strip()

    if not idp_entity_id:
        return False, translate("sso.test_entity_id_missing", lang)
    if not idp_sso_url:
        return False, translate("sso.test_sso_url_missing", lang)
    if not _secure_transport(idp_sso_url):
        return False, translate("sso.test_sso_url_insecure", lang)
    if not idp_cert:
        return False, translate("sso.test_cert_missing", lang)

    clean_cert = idp_cert.replace("-----BEGIN CERTIFICATE-----", "").replace("-----END CERTIFICATE-----", "").strip()
    clean_cert = "".join(clean_cert.split())
    if len(clean_cert) < 64:
        return False, translate("sso.test_cert_short", lang)

    try:
        base64.b64decode(clean_cert, validate=True)
    except Exception:
        return False, translate("sso.test_cert_not_base64", lang)

    if not saml_available():
        return False, translate("sso.test_saml_library_missing", lang)

    try:
        base = (base_url or "https://localhost").rstrip("/")
        check_config = SSOConfig(
            provider="saml",
            saml_enabled=True,
            base_url=base,
            idp_entity_id=idp_entity_id,
            idp_sso_url=idp_sso_url,
            idp_cert=clean_cert,
            domains=("example.com",),
        )
        xml_sp = sp_metadata(check_config)
        if not xml_sp or ("<md:EntityDescriptor" not in xml_sp and "<EntityDescriptor" not in xml_sp):
            return False, translate("sso.test_metadata_failed", lang)
    except Exception as e:
        return False, translate("sso.test_saml_failed", lang, detail=str(e))

    return True, translate("sso.test_saml_ok", lang)


# ---------------------------------------------------------------------------
# Wiring to this dashboard's routes
# ---------------------------------------------------------------------------

_write_secret_file = write_secret

PROVIDERS = ("", "oidc", "saml", "both", "all")
ROUTE_CALLBACK = ROUTE_OIDC_CALLBACK


def secret_path(base_dir: str) -> str:
    """The secret file, next to the recovery credential."""
    return os.path.join(base_dir or ".", SECRET_FILE)


def secret_is_from_env() -> bool:
    """The screen locks the field when the environment rules, as with the password."""
    return bool(secret_from_environment())


def read_secret(path_or_dir: str):
    """The secret in effect, or empty. Accepts a file or a directory."""
    if not path_or_dir:
        return ("", False) if path_or_dir is not None else ""
    if os.path.isdir(path_or_dir) or not os.path.basename(path_or_dir).endswith(SECRET_FILE):
        path = secret_path(path_or_dir) if os.path.isdir(path_or_dir) else path_or_dir
        return _read_secret_value(path)[0]
    return _read_secret_value(path_or_dir)


def write_secret(path_or_dir: str, value: str) -> bool:
    """Writes the 0600 secret to a directory or file. False when the disk refuses."""
    if not path_or_dir:
        return False
    if os.path.isdir(path_or_dir) or not os.path.basename(path_or_dir).endswith(SECRET_FILE):
        path = secret_path(path_or_dir)
    else:
        path = path_or_dir
    return _write_secret_file(path, str(value or "").strip())


def normalize_base_url(url: str) -> str:
    return str(url or "").strip().rstrip("/")


def safe_url(url: str) -> bool:
    """Accepts `https` anywhere and `http` only on loopback."""
    return _secure_transport(url)


def valid_base_url(url: str) -> bool:
    """EXACT public origin: scheme and host, no path, no query."""
    if not url:
        return False
    parts = urllib.parse.urlsplit(str(url).strip())
    if parts.scheme not in ("http", "https"):
        return False
    if not parts.netloc:
        return False
    if parts.path not in ("", "/") or parts.query or parts.fragment:
        return False
    return safe_url(url)


def redirect_uri(config: Dict[str, object]) -> str:
    """ALWAYS from the configuration, NEVER from the `Host` header."""
    return str(config.get("base_url") or "").rstrip("/") + ROUTE_OIDC_CALLBACK


def provider_name(config: Optional[Dict[str, object]]) -> str:
    """What the sign-in screen button calls the provider."""
    if not config:
        return ""
    if config.get("oidc_issuer") or config.get("issuer"):
        origin = str(config.get("issuer") or config.get("oidc_issuer") or "")
        return urllib.parse.urlsplit(origin).hostname or origin
    if config.get("idp_sso_url") or config.get("idp_entity_id"):
        origin = str(config.get("idp_sso_url") or config.get("idp_entity_id") or "")
        return urllib.parse.urlsplit(origin).hostname or origin
    return ""


def read_config(prefs_path: str) -> Dict[str, str]:
    """Everything the screen needs to show. NEVER includes the client secret."""
    from .prefs import get_preference

    def read(key: str, default: str = "") -> str:
        return (get_preference(prefs_path, key, default) or "").strip()

    prov = read(KEY_PROVIDER).lower()
    password_on = "1" if read(KEY_PASSWORD_ENABLED, "1") != "0" else "0"
    oidc_on = "1" if read(KEY_OIDC_ENABLED, "1" if prov in ("oidc", "both", "all") else "0") == "1" else "0"
    saml_on = "1" if read(KEY_SAML_ENABLED, "1" if prov in ("saml", "both", "all") else "0") == "1" else "0"

    base_url = read(KEY_BASE_URL).rstrip("/")
    issuer = read(KEY_OIDC_ISSUER).rstrip("/")
    client_id = read(KEY_OIDC_CLIENT_ID)
    scopes = read(KEY_OIDC_SCOPES) or DEFAULT_SCOPES
    idp_entity = read(KEY_SAML_IDP_ENTITY_ID)
    idp_sso = read(KEY_SAML_IDP_SSO_URL)
    idp_cert = read(KEY_SAML_IDP_CERT)

    return {
        "enabled": prov,
        "password_enabled": password_on,
        "oidc_enabled": oidc_on,
        "saml_enabled": saml_on,
        "base_url": base_url,
        "issuer": issuer,
        "oidc_issuer": issuer,
        "client_id": client_id,
        "oidc_client_id": client_id,
        "scopes": scopes,
        "oidc_scopes": scopes,
        "idp_entity_id": idp_entity,
        "saml_idp_entity_id": idp_entity,
        "idp_sso_url": idp_sso,
        "saml_idp_sso_url": idp_sso,
        "idp_cert": idp_cert,
        "saml_idp_cert": idp_cert,
        "allowed_domains": read(KEY_ALLOWED_DOMAINS),
        "allowed_emails": read(KEY_ALLOWED_EMAILS),
        "updated_at": read(KEY_UPDATED_AT),
    }


def save_config(prefs_path: str, fields: Dict[str, str]) -> bool:
    """Writes the non-sensitive configuration. The secret has its own path."""
    password_on = "1" if str(fields.get("password_enabled", "1")).strip() in ("1", "true", "on", "yes") else "0"

    prov_in = str(fields.get("enabled", "")).strip().lower()
    if "oidc_enabled" in fields:
        oidc_on = "1" if str(fields.get("oidc_enabled", "")).strip() in ("1", "true", "on", "yes") else "0"
    else:
        oidc_on = "1" if prov_in in ("oidc", "both", "all") else "0"

    if "saml_enabled" in fields:
        saml_on = "1" if str(fields.get("saml_enabled", "")).strip() in ("1", "true", "on", "yes") else "0"
    else:
        saml_on = "1" if prov_in in ("saml", "both", "all") else "0"

    if prov_in == "":
        if "oidc_enabled" not in fields and "saml_enabled" not in fields:
            oidc_on = "0"
            saml_on = "0"

    if oidc_on == "1" and saml_on == "1":
        prov = "both"
    elif oidc_on == "1":
        prov = "oidc"
    elif saml_on == "1":
        prov = "saml"
    else:
        prov = ""

    idp_entity = (fields.get("idp_entity_id") or fields.get("saml_idp_entity_id") or "").strip()
    idp_sso = (fields.get("idp_sso_url") or fields.get("saml_idp_sso_url") or "").strip()
    idp_cert = (fields.get("idp_cert") or fields.get("saml_idp_cert") or "").strip()

    return save(prefs_path, {
        KEY_PROVIDER: prov,
        KEY_PASSWORD_ENABLED: password_on,
        KEY_OIDC_ENABLED: oidc_on,
        KEY_SAML_ENABLED: saml_on,
        KEY_BASE_URL: normalize_base_url(fields.get("base_url", "")),
        KEY_OIDC_ISSUER: normalize_base_url(fields.get("issuer", "") or fields.get("oidc_issuer", "")),
        KEY_OIDC_CLIENT_ID: (fields.get("client_id") or fields.get("oidc_client_id") or "").strip(),
        KEY_OIDC_SCOPES: (fields.get("scopes") or fields.get("oidc_scopes") or "").strip() or DEFAULT_SCOPES,
        KEY_SAML_IDP_ENTITY_ID: idp_entity,
        KEY_SAML_IDP_SSO_URL: idp_sso,
        KEY_SAML_IDP_CERT: idp_cert,
        KEY_ALLOWED_DOMAINS: fields.get("allowed_domains", ""),
        KEY_ALLOWED_EMAILS: fields.get("allowed_emails", ""),
    })


def config_problems(fields: Dict[str, str], has_secret: bool) -> Tuple[str, ...]:
    """Translation keys for what keeps OIDC SSO from being ENABLED."""
    problems = []
    if not valid_base_url(fields.get("base_url", "")):
        problems.append("sso.need_base_url")
    if not str(fields.get("issuer", "")).strip() or not safe_url(fields.get("issuer", "")):
        problems.append("sso.need_issuer")
    if not str(fields.get("client_id", "")).strip():
        problems.append("sso.need_client_id")
    if not has_secret:
        problems.append("sso.need_secret")
    if not split_list(fields.get("allowed_domains", "")) and not split_list(
        fields.get("allowed_emails", "")
    ):
        problems.append("sso.need_allowlist")
    return tuple(problems)


def saml_problems(fields: Dict[str, str]) -> Tuple[str, ...]:
    """Translation keys for what keeps SAML2 SSO from being ENABLED."""
    problems = []
    if not valid_base_url(fields.get("base_url", "")):
        problems.append("sso.need_base_url")
    if not str(fields.get("idp_entity_id", "")).strip():
        problems.append("sso.save_refused_fields")
    if not str(fields.get("idp_sso_url", "")).strip() or not safe_url(fields.get("idp_sso_url", "")):
        problems.append("sso.save_refused_fields")
    if not str(fields.get("idp_cert", "")).strip():
        problems.append("sso.save_refused_fields")
    if not saml_available():
        problems.append("sso.save_refused_saml")
    if not split_list(fields.get("allowed_domains", "")) and not split_list(
        fields.get("allowed_emails", "")
    ):
        problems.append("sso.need_allowlist")
    return tuple(problems)


def effective_config(prefs_path: str, base_dir: str) -> Optional[Dict[str, object]]:
    """The configuration the flow uses, or None when SSO must not work."""
    if disabled_by_environment():
        return None

    fields = read_config(prefs_path)
    prov = fields.get("enabled", "")
    oidc_active = fields.get("oidc_enabled") == "1" or prov in ("oidc", "both", "all")
    saml_active = fields.get("saml_enabled") == "1" or prov in ("saml", "both", "all")

    if not oidc_active and not saml_active:
        return None

    secret = read_secret(base_dir) if base_dir else ""
    oidc_valid = bool(oidc_active and not config_problems(fields, bool(secret)))
    saml_valid = bool(saml_active and not saml_problems(fields))

    if not oidc_valid and not saml_valid:
        return None

    return {
        "enabled": prov,
        "password_enabled": fields.get("password_enabled") != "0",
        "oidc_enabled": oidc_valid,
        "saml_enabled": saml_valid,
        "base_url": normalize_base_url(fields.get("base_url", "")),
        "issuer": normalize_base_url(fields.get("issuer", "")),
        "oidc_issuer": normalize_base_url(fields.get("issuer", "")),
        "client_id": fields.get("client_id", ""),
        "client_secret": secret,
        "scopes": fields.get("scopes", "") or DEFAULT_SCOPES,
        "idp_entity_id": fields.get("idp_entity_id", ""),
        "idp_sso_url": fields.get("idp_sso_url", ""),
        "idp_cert": fields.get("idp_cert", ""),
        "allowed_domains": fields.get("allowed_domains", ""),
        "allowed_emails": fields.get("allowed_emails", ""),
    }


def _to_bool(val: Any, default: bool = False) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s in ("1", "true", "on", "yes"):
        return True
    if s in ("0", "false", "off", "no", ""):
        return False
    return default


def _config_from(config: Dict[str, object]) -> SSOConfig:
    """The dictionary the routes carry, in the core's format."""
    def field_name(*names: str) -> str:
        for name in names:
            value = str(config.get(name) or "").strip()
            if value:
                return value
        return ""

    prov = str(config.get("enabled", "")).strip().lower()

    if "oidc_enabled" in config:
        oidc_on = _to_bool(config.get("oidc_enabled"))
    else:
        oidc_on = prov in ("oidc", "both", "all")

    if "saml_enabled" in config:
        saml_on = _to_bool(config.get("saml_enabled"))
    else:
        saml_on = prov in ("saml", "both", "all")

    if "password_enabled" in config:
        password_on = _to_bool(config.get("password_enabled"), default=True)
    else:
        password_on = True

    if prov == "" and "oidc_enabled" not in config and "saml_enabled" not in config:
        oidc_on = False
        saml_on = False

    return SSOConfig(
        provider=prov,
        oidc_enabled=oidc_on,
        saml_enabled=saml_on,
        password_enabled=password_on,
        base_url=field_name("base_url").rstrip("/"),
        issuer=field_name("issuer", "oidc_issuer").rstrip("/"),
        client_id=field_name("client_id", "oidc_client_id"),
        scopes=field_name("scopes", "oidc_scopes") or DEFAULT_SCOPES,
        idp_entity_id=field_name("idp_entity_id", "saml_idp_entity_id"),
        idp_sso_url=field_name("idp_sso_url", "saml_idp_sso_url"),
        idp_cert=field_name("idp_cert", "saml_idp_cert"),
        domains=split_list(field_name("allowed_domains")),
        emails=split_list(field_name("allowed_emails")),
        has_secret=bool(config.get("client_secret")),
    )


def clear_discovery_cache() -> None:
    """Clears the cached document. The issuer may have changed on the screen."""
    forget_discoveries()


def try_discover(issuer: str, now: Optional[float] = None) -> Optional[Dict[str, object]]:
    """The issuer document, or None if it does not answer. SSOFailure if insecure."""
    if not _secure_transport(issuer):
        raise SSOFailure("the issuer needs HTTPS outside loopback")
    try:
        return discover(issuer, now=now)
    except SSOFailure:
        return None


def authorization_url(
    arg1: Any,
    arg2: Any,
    state: str,
    nonce: str,
    challenge_or_verifier: str,
) -> str:
    """Where we send the browser. `redirect_uri` comes from the configuration."""
    if isinstance(arg1, dict) and "authorization_endpoint" in arg1:
        doc = arg1
        cfg = _config_from(arg2) if isinstance(arg2, dict) else arg2
        challenge = challenge_for(challenge_or_verifier)
    elif isinstance(arg2, dict) and "authorization_endpoint" in arg2:
        doc = arg2
        cfg = _config_from(arg1) if isinstance(arg1, dict) else arg1
        challenge = challenge_or_verifier
    elif isinstance(arg1, SSOConfig):
        cfg = arg1
        doc = arg2
        challenge = challenge_or_verifier
    else:
        cfg = _config_from(arg2) if isinstance(arg2, dict) else arg2
        doc = arg1
        challenge = challenge_or_verifier

    target = str(doc.get("authorization_endpoint") if isinstance(doc, dict) else getattr(doc, "authorization_endpoint", "") or "")
    separator = "&" if "?" in target else "?"
    return target + separator + urllib.parse.urlencode(
        authorization_params(cfg, state, nonce, challenge)
    )


def finish_login(*, config: Dict[str, object], state: Optional[Dict[str, str]],
                  params: Dict[str, str],
                  now: Optional[float] = None) -> Tuple[str, str]:
    """Validates the provider's return. Returns (email, refusal_reason)."""
    target = _config_from(config)
    try:
        if not state or not state.get("state"):
            raise SSOFailure("state cookie missing or corrupted")
        if not same_text(str(params.get("state") or ""), str(state["state"])):
            raise SSOFailure("state differs from the one stored in the cookie")
        if state_already_used(str(state["state"]), now):
            raise SSOFailure("state already spent: repeated return")
        if params.get("error"):
            raise SSOFailure("the provider returned an authorization error")
        code = str(params.get("code") or "").strip()
        if not code:
            raise SSOFailure("code missing from the provider's return")

        document = discover(target.issuer, now=now)
        tokens = exchange_code(
            document, target, str(config.get("client_secret") or ""), code,
            str(state.get("verifier") or ""),
        )
        payload = decode_payload(tokens["id_token"])
        verify_id_token(payload, target, str(state.get("nonce") or ""), now=now)
        email = email_from_userinfo(fetch_userinfo(document, tokens["access_token"]), payload)
        if not email_allowed(email, target):
            raise SSOFailure("email not on the allowlist")
    except SSOFailure as error:
        return "", error.detail
    return email, ""


# Aliases so calls converge across the dashboards
def resolve_client_secret(path_or_dir: str) -> str:
    """Returns only the secret, as a string, read from the file or directory."""
    if not path_or_dir:
        return ""
    if os.path.isdir(path_or_dir):
        path = secret_path(path_or_dir)
    else:
        path = path_or_dir
    return _read_secret_value(path)[0]


def has_client_secret(base_dir: str) -> bool:
    return bool(resolve_client_secret(base_dir))


save_client_secret = write_secret


def allowlist_is_empty(config: Dict[str, object]) -> bool:
    return not split_list(str(config.get("allowed_domains") or "")) and not split_list(
        str(config.get("allowed_emails") or "")
    )


def oidc_is_complete(config: Dict[str, object], secret_file_path: str) -> bool:
    c = _config_from(config)
    c.has_secret = bool(resolve_client_secret(secret_file_path))
    return c.oidc_is_on()


def active_provider(config: Dict[str, object], secret_file_path: str) -> str:
    if disabled_by_environment():
        return ""
    if not config:
        return ""
    c = _config_from(config)
    c.has_secret = bool(resolve_client_secret(secret_file_path))
    if c.oidc_is_on() and c.saml_is_on():
        return "both"
    if c.oidc_is_on():
        return "oidc"
    if c.saml_is_on():
        return "saml"
    return ""


def new_pkce_challenge() -> Tuple[str, str]:
    verifier = new_verifier()
    return verifier, challenge_for(verifier)


def consume_state(state: str, now: Optional[float] = None) -> bool:
    return not state_already_used(state, now)


def finish_callback(
    config: Dict[str, object],
    secret_file_path: str,
    query_state: str,
    code: str,
    query_error: str,
    state_cookie: str,
    now: Optional[float] = None,
) -> str:
    from . import session
    state = session.read_sso_state(state_cookie, now=now) if state_cookie else None
    params = {"state": query_state, "code": code}
    if query_error:
        params["error"] = query_error
    email, reason = finish_login(config=config, state=state, params=params, now=now)
    if not email:
        raise SSOFailure(reason)
    return email


SSOError = SSOFailure

