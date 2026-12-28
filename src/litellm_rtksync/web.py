"""Dashboard of this synchronizer, rendered entirely on the server.

This module handles transport — routes, authentication, headers and actions.
All the HTML lives in `render.py`, and everything that knows WHICH gateway is
involved lives in `gateway.py`: mixing these three things in a single file is
what made the sibling dashboards diverge without anyone noticing.

The same posture in all three, for the same reasons:

- no JavaScript fetching data: the page arrives ready, so there is no public
  endpoint serving gateway state;
- security headers on **every** response, including the 401 body — which is
  what the browser shows when ESC is pressed on the Basic Auth dialog;
- no credential appears in a response body, log or banner;
- a POST from another origin is refused, because the browser attaches Basic
  Auth by itself to a third-party form;
- a route this server does not serve answers 404 BEFORE any session
  requirement: "you need to sign in" and "this does not exist" are different
  answers to different questions.
"""

import base64
import io
import json
import os
import re
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import parse_qs, urlencode, urlparse

from .auth import RECOVERY_USER, constant_time_equals
from .config import Settings
from .i18n import DEFAULT_LANGUAGE, LANGUAGES, normalize_language, translate
from .identity import PRODUCT_NAME
from .logs import get_logger
from .prefs import get_preference, set_preference
from .resources import SCRIPT_SOURCES
from . import boundary, legacy, protection, session, sso
from .render import render_dashboard, render_login_page, render_notice_page
from .cron import CronScheduler
from .gateway import card_counters, fallback_combos, status_counters
from .messages import in_language, localized
from .models import RegisteredModelRecord, VirtualKeyRecord, group_connections

# Lifetime of the gateway probe result. /healthz is called every 15s by Docker;
# without a cache, each call would make an outbound HTTP request of up to 3s,
# delaying the response beyond the probe timeout.
GATEWAY_PROBE_TTL_SECONDS = 30.0

# Socket errors that only mean "the client gave up before reading the
# response" — normal health check behavior, not a server failure.
CLIENT_DISCONNECT_ERRORS = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)

# Gateway probe cache, shared among the server threads.
_gateway_probe_cache: Dict[str, tuple] = {}
_gateway_probe_lock = threading.Lock()
# What the last real probe measured, for the gateway card: a cached answer takes no time.
_gateway_probe_measures: Dict[str, Dict[str, int]] = {}


def strip_markup(text: str) -> str:
    """Strips the tags from a catalog text destined to become a plain notice."""
    return re.sub(r"<[^>]+>", "", text)


class QuietThreadingHTTPServer(boundary.CappedServer):
    """Multithreaded server that does not clutter the log when the client disconnects early."""

    daemon_threads = True
    request_queue_size = 64

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, CLIENT_DISCONNECT_ERRORS):
            return
        super().handle_error(request, client_address)


class DashboardHandler(BaseHTTPRequestHandler):
    """Dashboard routes, from authentication to rendering, without a line of HTML."""

    # The Server header went on the FIRST line of every response -- including the
    # 401, before any authentication -- announcing "BaseHTTP/0.6 Python/3.14.7",
    # that is, the exact interpreter version, right above the CSP and the
    # X-Frame-Options that the rest of the headers install. An exact version is
    # what a scanner needs to pick the right exploit.
    #
    # version_string() is also overridden because BaseHTTPRequestHandler
    # concatenates server_version + " " + sys_version: with an empty sys_version,
    # the response goes out with a leftover space at the end of the value.
    server_version = PRODUCT_NAME
    sys_version = ""

    def version_string(self) -> str:
        return self.server_version

    settings: Optional[Settings] = None
    cron_scheduler: Optional[Any] = None
    # Who signed in on this request. Only the name: the password dies at the check,
    # and keeping the whole pair would leave it within reach of any rendering code.
    authenticated_user: str = ""
    # Seconds a socket read or write may stay idle. Without this (the default is to
    # wait forever) a connection that sends nothing held a thread and a descriptor
    # until the other side gave up.
    timeout = 30
    # Largest POST body accepted. The largest form of the dashboard is the
    # federated access one, with a certificate inside: it fits with plenty of room.
    BODY_LIMIT = 1024 * 1024
    # Seconds until the Basic door checks passwords for this address again.
    basic_auth_delay: int = 0
    # The cookie session of this request; None when whoever got in used Basic.
    current_session: Optional[session.Session] = None
    # Deadline for the whole request; the `timeout` above is only per read.
    REQUEST_DEADLINE = boundary.REQUEST_DEADLINE
    engine: Optional[Any] = None
    last_cycle: Dict[str, Any] = {}
    _lock = threading.Lock()

    def setup(self):
        super().setup()
        self.rfile.close()
        self.rfile = io.BufferedReader(
            boundary.DeadlineReader(self.connection, self.REQUEST_DEADLINE, self.timeout)
        )

    def log_message(self, format, *args):
        # The http.server access log writes to stderr without going through the
        # logger, and carries the whole request line. Silenced.
        return

    # -- authentication -----------------------------------------------------

    def check_auth(self) -> bool:
        """Two doors, and they do NOT serve the same visitor.

        The cookie is the browser's door, and it is the only one with a lock on the
        inside: "Sign out" ends the session on the server and erases the cookie. Basic
        Auth has no logout -- the browser stores the credential and resends it by
        itself until the window closes, and there is no header that tells it to forget.
        While navigation accepted Basic, the Sign out button erased the cookie and the
        next visit got in again through the other door: the button lied.

        That is why whoever asks for HTML (a browser) needs a SESSION, and only that.
        Whoever does not ask for HTML -- curl, script, monitoring -- keeps Basic Auth,
        which is the scheme those tools know how to use without keeping state, and for
        which "sign out" means nothing.
        """
        self.basic_auth_delay = 0
        self.current_session = None
        if not self.settings:
            return True

        opened = session.read_session(
            session.session_from_header(self.headers.get("Cookie", ""))
        )
        if (
            opened
            and opened.user.startswith(sso.FEDERATED_SESSION_PREFIX)
            and not sso.federated_session_still_valid(opened.user, self.sso_config())
        ):
            # Dropped from the allowlist, or federated access was turned off: the cookie is
            # still within its validity, but the person would no longer get in.
            opened = None
        if opened:
            self.current_session = opened
            self.authenticated_user = opened.user
            return True

        if "text/html" in self.headers.get("Accept", ""):
            return False

        header = self.headers.get("Authorization", "")
        if not header.startswith("Basic "):
            return False
        # The attempt cap applies here too, in a window of this door only. Once it is
        # used up the password is not even checked: answering differently for the right
        # password would hand out the verdict the cap exists to deny.
        address = self.client_ip()
        key = protection.basic_key(address)
        exhausted, retry_after = protection.window_exhausted(key)
        if exhausted:
            self.basic_auth_delay = retry_after
            return False
        try:
            decoded = base64.b64decode(header[6:].strip()).decode("utf-8")
        except Exception:
            return False
        if ":" not in decoded:
            return False
        user, password = decoded.split(":", 1)
        # One check at a time, from the question to recording the failure: in parallel,
        # all requests passed the question above before the first failure was recorded,
        # and the cap did not hold back whoever opened many connections.
        with protection.PASSWORD_CHECK_LOCK:
            exhausted, retry_after = protection.window_exhausted(key)
            if exhausted:
                self.basic_auth_delay = retry_after
                return False
            if self.check_basic(user, password):
                self.authenticated_user = user
                return True
            # Only the failure is recorded: every Basic request brings the credential, and
            # counting the ones that succeed would make monitoring use up the window.
            protection.register_attempt(key)
            now_full = protection.window_exhausted(key)[0]
        legacy.log_login_failure(
            get_logger(), "[LOGIN] credential refused at the Basic door, from %s", address)
        if now_full:
            legacy.log_login_failure(
                get_logger(), "[LOGIN] attempt cap reached at the Basic door, from %s", address)
        return False

    def check_basic(self, user: str, password: str) -> bool:
        """The password of this door. With local login disabled, only the recovery one.

        It is the emergency exit, not a second form through which the password that was
        disabled would keep getting in.
        """
        if sso.load(self.prefs_path(), self.sso_base_dir()).password_is_on():
            # Saved credentials, factory default and the recovery one are evaluated in
            # Settings, in a single place.
            return self.settings.verify_credentials(user, password)
        return self.settings.is_recovery_credential(user, password)

    def client_ip(self) -> str:
        """The address the throttle counts: the connection's, or what a listed proxy declared."""
        return boundary.client_ip(
            protection.client_ip(self.client_address),
            self.headers.get_all("X-Forwarded-For"),
            getattr(self.settings, "trusted_proxies", ()),
        )

    def require_auth(self) -> bool:
        """Lets through whoever has a session or valid Basic; answers the rest itself."""
        if self.check_auth():
            return True

        if self.basic_auth_delay:
            self.send_429(self.basic_auth_delay)
            return False

        lang = self.resolve_language()

        # Whoever asked for HTML is a browser: we send them to the form, which is our
        # own page -- translated, with the dashboard's look and with logout. The 401
        # with WWW-Authenticate stays for whoever did NOT ask for HTML (curl, scripts,
        # monitoring), which is who knows how to answer it.
        if "text/html" in self.headers.get("Accept", "") and urlparse(self.path).path != "/login":
            self.send_response(HTTPStatus.FOUND)
            self.send_header("Location", "/login")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return False

        body = render_notice_page(
            translate("auth.required", lang), translate("auth.required_body", lang), lang=lang
        )
        self.send_response(HTTPStatus.UNAUTHORIZED)
        self.send_header("WWW-Authenticate", f'Basic realm="{PRODUCT_NAME}"')
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.write_body(body)
        return False

    def is_same_origin_request(self) -> bool:
        """Refuses a POST triggered by another site.

        The browser attaches the cookie and Basic Auth by itself, and a urlencoded form
        does not trigger a preflight: without this check, a malicious page would change
        the dashboard password. With a cookie session, a request with no proof of origin
        is refused; a script with Basic sends none.
        """
        with_session = self.current_session is not None
        return boundary.same_origin(self.headers, browser=with_session, with_session=with_session)

    # -- headers ------------------------------------------------------------

    # Security policy applied to ALL responses, not only the main page: the 401,
    # the changed-credentials notice and the redirects are also HTML that the
    # browser renders.
    SECURITY_HEADERS = (
        ("Referrer-Policy", "same-origin"),
        ("X-Content-Type-Options", "nosniff"),
        ("X-Frame-Options", "DENY"),
        (
            "Content-Security-Policy",
            # Restricted to what the page really loads: Bootstrap and the icons come from
            # jsDelivr, the fonts from Google. connect-src 'self' because the dashboard is
            # rendered entirely on the server, so injected HTML has nowhere to exfiltrate
            # to.
            "default-src 'self'; "
            f"script-src {SCRIPT_SOURCES}; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net "
            "https://fonts.googleapis.com; "
            "font-src 'self' https://cdn.jsdelivr.net https://fonts.gstatic.com data:; "
            # The flags of the language selector are SVGs that the flag-icons CSS fetches
            # from the same CDN. Without this origin they simply do not show, and there is
            # no visible error on the screen to reveal that they are missing.
            "img-src 'self' data: https://cdn.jsdelivr.net; "
            "connect-src 'self'; "
            "form-action 'self'; "
            "frame-ancestors 'none'; "
            "base-uri 'none'"
        ),
    )

    def end_headers(self):
        """Injects the security headers before closing the block.

        Here and not in the route: the 401 and the notice page are also HTML that the
        browser renders, and emitting them only on the main page left exactly those two
        with no protection at all.
        """
        sent_headers = {name for name, _ in self._headers_buffer_names()}
        for name, value in self.SECURITY_HEADERS:
            if name.lower() not in sent_headers:
                self.send_header(name, value)
        super().end_headers()

    def _headers_buffer_names(self):
        """Names already queued on this response, so that no header is duplicated."""
        for line in getattr(self, "_headers_buffer", []) or []:
            try:
                text = line.decode("latin-1", "ignore")
            except Exception:
                continue
            if ":" in text:
                yield text.split(":", 1)[0].strip().lower(), text

    # -- routes -------------------------------------------------------------

    # Routes this server knows. It serves a single decision, made BEFORE requiring
    # a session: what is not here is a 404, not an invitation to sign in and then
    # find out the page never existed.
    #
    # A REAL, protected route still sends to /login -- that is the difference
    # between "you need to sign in" and "this does not exist".
    KNOWN_ROUTES = {
        "/", "/index.html", "/healthz", "/login", "/logout", "/robots.txt",
        "/favicon.ico", "/credentials-updated",
    }
    KNOWN_PREFIXES = ("/api/", "/actions/")

    def route_exists(self, path: str) -> bool:
        if path in self.KNOWN_ROUTES or path.startswith(self.KNOWN_PREFIXES):
            return True
        # WITHOUT CONFIGURATION, NOTHING CHANGES: the federated access routes only
        # exist when a provider is configured AND enabled. Disabled, they return 404
        # through the same path as any other route that never existed -- a dashboard
        # that never enabled SSO has no new surface to probe.
        return path.startswith("/sso/") and self.sso_is_on()

    def refuse_unknown_route(self, path: str) -> bool:
        """Returns True and answers 404 when the route does not exist on this server."""
        if self.route_exists(path):
            return False
        self.send_error(HTTPStatus.NOT_FOUND, "Not found")
        return True

    def public_address(self) -> str:
        """The public URL the federated access declares, if any."""
        if not self.settings:
            return ""
        return sso.load(self.prefs_path(), self.sso_base_dir()).base_url

    def refuse_unknown_host(self) -> bool:
        """421 for a `Host` the dashboard does not recognize. See `boundary.host_accepted`."""
        header = self.headers.get("Host", "")
        if boundary.host_accepted(
            header, getattr(self.settings, "allowed_hosts", ()), self.public_address
        ):
            return False
        if boundary.should_warn(header):
            get_logger().warning(
                "[DASHBOARD] request refused: the Host %s is not in ALLOWED_HOSTS", header
            )
        lang = self.resolve_language()
        self.respond_html(
            render_notice_page(
                translate("security.host_title", lang), translate("security.host_body", lang), lang=lang
            ),
            HTTPStatus.MISDIRECTED_REQUEST,
        )
        return True

    def do_GET(self):
        # One configuration read per request: the connection can be reused, and a
        # configuration saved on the previous request has to apply on the next one.
        self._sso_config_cache = None
        self.path = legacy.current_path(self.path)
        path = urlparse(self.path).path
        if self.refuse_unknown_route(path):
            return
        if path == "/healthz":
            self.serve_healthz()
            return
        if self.refuse_unknown_host():
            return

        # Public on purpose, and served before the session: a crawler has no
        # credential, and the only way for it to read the rule is for the rule not to
        # require one. The dashboard must not appear in any search index.
        if path == "/robots.txt":
            body = b"User-agent: *\nDisallow: /\n"
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.write_body(body)
            return

        # The sign-in page is public by definition: requiring a session to show the
        # form that creates the session would be a closed circle.
        if path == "/login":
            query = parse_qs(urlparse(self.path).query)
            message = ""
            if "logout" in query:
                message = translate("auth.logged_out", self.resolve_language())
            self.serve_login_page(message=message)
            return

        # Served BEFORE require_auth on purpose: the browser still has the old password
        # at this instant, and requiring authentication here would give a raw 401
        # exactly after the change had worked.
        if path == "/credentials-updated":
            self.serve_credentials_updated()
            return

        # The trip to the identity provider and back happen WITHOUT a session -- the
        # session is what they exist to create, and the one calling back is the
        # provider, which has no cookie of ours to present. All of them go through the
        # SAME per-address cap as the sign-in form, and all only exist when federated
        # access is enabled (see `route_exists`).
        if path == "/sso/oidc/start":
            self.start_oidc()
            return
        if path == "/sso/oidc/callback" or path.rstrip("/") == "/sso/callback":
            self.receive_oidc()
            return

        if path == "/sso/saml/start":
            self.start_saml()
            return

        if path == "/favicon.ico":
            self.serve_favicon()
            return

        if not self.require_auth():
            return

        if path in ("/", "/index.html"):
            self.serve_dashboard(parse_qs(urlparse(self.path).query))
        elif path == "/api/status":
            self.serve_api_status()
        elif path == "/sso/saml/metadata":
            # Protected on purpose: see serve_saml_metadata.
            self.serve_saml_metadata()
        elif path == "/api/cron-status":
            self.serve_cron_status()
        elif path == "/logout":
            self.handle_logout()
        else:
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def do_POST(self):
        self._sso_config_cache = None
        self.path = legacy.current_path(self.path)
        if self.refuse_unknown_host():
            return
        request_path = urlparse(self.path).path
        if request_path == "/login":
            self.handle_login()
            return
        if request_path == "/logout":
            self.handle_logout()
            return

        # The ACS is triggered by the PROVIDER, from another origin and still with no
        # session: this POST is what creates the session. The same-origin guard would
        # always refuse it, and it does not depend on that guard -- authenticity comes
        # from the XML signature and InResponseTo, not from the Origin header.
        if request_path == "/sso/saml/acs":
            # Public only while single sign-on is on, like the other /sso/ routes.
            if self.refuse_unknown_route(request_path):
                return
            self.receive_saml()
            return

        if not self.require_auth():
            return

        if not self.is_same_origin_request():
            # Redirects with a notice instead of returning a raw 403: the operator needs to
            # understand what happened, and a 403 on the screen after trying to change the
            # password looks like a dashboard defect.
            self.redirect_to_dashboard(
                "danger", translate("security.cross_origin", self.resolve_language())
            )
            return

        body = self.read_body()
        if body is None:
            return
        fields = parse_qs(body.decode("utf-8", errors="replace"))

        route = urlparse(self.path).path
        fields = legacy.current_fields(route, fields)
        # Dashboard actions: they run and redirect back to the rendered page
        # (POST-Redirect-GET), with no JSON in the browser. The notice travels in the
        # query string, and the jQuery from `render.py` removes it from the address bar
        # as soon as the page draws -- otherwise F5 would bring back the message about
        # something that already happened.
        if route.startswith("/actions/"):
            self.handle_dashboard_action(route, fields)
            return
        if route == "/api/sso/test-oidc":
            self.handle_sso_test_oidc(body)
            return
        if route == "/api/sso/test-saml":
            self.handle_sso_test_saml(body)
            return
        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    # -- responses ----------------------------------------------------------

    def write_body(self, body: bytes) -> None:
        """Writes the body, tolerating a client that closed the connection before reading."""
        try:
            self.wfile.write(body)
        except CLIENT_DISCONNECT_ERRORS:
            # The browser closed before reading. It is not a server error, and letting it
            # propagate filled the log with tracebacks on every canceled reload.
            self.close_connection = True

    def respond_html(self, body: bytes, status: HTTPStatus = HTTPStatus.OK) -> None:
        """Complete HTML response: Content-Length computed before any write."""
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        query = parse_qs(urlparse(self.path).query)
        if "lang" in query and query["lang"]:
            lang = normalize_language(query["lang"][0])
            if lang in LANGUAGES:
                self.send_header(
                    "Set-Cookie",
                    session.language_cookie_header(lang, secure=self.is_secure_connection()),
                )
                if self.settings and getattr(self, "authenticated_user", None):
                    try:
                        set_preference(self.prefs_path(), "language", lang)
                    except Exception:
                        pass
        self.end_headers()
        self.write_body(body)

    def respond_json(self, body: bytes) -> None:
        """JSON response. Never cacheable: what it carries is live state."""
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.write_body(body)

    def redirect_to_dashboard(self, tone: str, message: str) -> None:
        """Goes back to the page with a result message (POST-Redirect-GET)."""
        query = urlencode({"notice": message, "tone": tone})
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", f"/?{query}")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def read_body(self) -> Optional[bytes]:
        """POST body. `None` when the declared size is unusable; then it already answered.

        Three of the body reads happen before any credential. With no cap, each
        megabyte sent cost three times as much memory in the process that also syncs;
        and a negative size meant reading until the other side closed the connection.
        """
        # ASCII digits only: `int` also accepts "+7" and "1_0", which are not a size
        # and which another reader of the same request (a proxy in front) understands
        # differently, or refuses. `isascii` comes along because "²" passes `isdigit`
        # and raises in `int`.
        declared_length = str(self.headers.get("Content-Length") or "0").strip()
        size = int(declared_length) if declared_length.isascii() and declared_length.isdigit() else -1
        if size < 0:
            self.close_connection = True
            self.send_error(HTTPStatus.BAD_REQUEST, "Bad Content-Length")
            return None
        if size > self.BODY_LIMIT:
            # Refused without reading: the body stays in the socket, and the connection is closed.
            self.close_connection = True
            self.send_error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Body too large")
            return None
        return self.rfile.read(size) if size else b""

    def send_429(self, retry_after_seconds: int) -> None:
        """Too many requests: 429 with Retry-After, which is what a correct client reads."""
        lang = self.resolve_language()
        body = render_notice_page(
            translate("auth.too_many", lang),
            translate("auth.too_many_body", lang, seconds=retry_after_seconds), lang=lang,
        )
        self.send_response(HTTPStatus.TOO_MANY_REQUESTS)
        self.send_header("Retry-After", str(retry_after_seconds))
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.write_body(body)

    def serve_credentials_updated(self) -> None:
        """Confirms the password change without requiring the credential that just changed."""
        lang = self.resolve_language()
        self.respond_html(
            render_notice_page(
                translate("auth.updated_title", lang),
                translate("auth.updated_body", lang),
                translate("auth.updated_link", lang), lang=lang,
            )
        )

    def serve_cron_status(self) -> None:
        """Scheduler state. The history only carries counts and actions, never a credential."""
        cron = self.cron_scheduler.get_status() if self.cron_scheduler else {"active": False}
        self.respond_json(json.dumps(cron, ensure_ascii=False, indent=2).encode("utf-8"))

    def serve_healthz(self) -> None:
        """Docker health check: cheap, no browser cache and no exception in the log.

        The gateway probe goes through probe_gateway, which memoizes the result;
        without that every probe paid up to 3s of outbound HTTP and blew the
        healthcheck timeout, which closed the socket and generated BrokenPipeError.
        """
        gateway_ok = self.probe_gateway()

        if gateway_ok:
            status, body = HTTPStatus.OK, b"OK"
        else:
            status, body = HTTPStatus.SERVICE_UNAVAILABLE, b"LITELLM_UNREACHABLE"

        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.write_body(body)

    # -- sign-in ------------------------------------------------------------


    def serve_favicon(self) -> None:
        """204: the tab icon comes from the embedded data URI, not from a file.

        Serving the SVG from here would put it behind authentication, and the tab would
        have no icon until the operator signed in -- that is why it became a data URI.
        But returning 404 would make the browser log an error on every visit, since it
        requests `/favicon.ico` on its own. 204 ends the conversation with no body and
        no error.
        """
        self.send_response(HTTPStatus.NO_CONTENT)
        for name, value in self.SECURITY_HEADERS:
            self.send_header(name, value)
        self.send_header("Cache-Control", "public, max-age=86400")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def login_page(
        self, lang: str, error: str = "", with_challenge: bool = True, message: str = ""
    ) -> bytes:
        """Builds the sign-in form with the challenge the address deserves.

        The page always shows the challenge. The server requires an answer after a few
        failures, and checks it whenever one is sent.

        `with_challenge=False` is the federated access refusal, for the opposite
        reason: there the page has to come out IDENTICAL for every failure, and a new
        random challenge on each refusal would change the body -- which is exactly the
        signal that tells the attacker at which point of the flow they stopped.
        """
        challenge = protection.new_challenge() if with_challenge else ""
        cfg = sso.load(self.prefs_path(), self.sso_base_dir())
        oidc_label_name = ""
        if cfg.oidc_is_on() and sso.try_discover(cfg.issuer):
            oidc_label_name = cfg.oidc_name()
        saml_label_name = ""
        if cfg.saml_is_on():
            saml_label_name = cfg.saml_name()
        return render_login_page(
            lang,
            error,
            challenge,
            protection.DIFFICULTY,
            oidc_label_name=oidc_label_name,
            saml_label_name=saml_label_name,
            password_enabled=cfg.password_is_on(),
            message=message,
        )

    def serve_login_page(self, error: str = "", message: str = "") -> None:
        """Sign-in form: the browser's door into the dashboard."""
        self.respond_html(self.login_page(self.resolve_language(), error, message=message))

    def is_secure_connection(self) -> bool:
        """Determines whether the request came over a secure channel (HTTPS).

        Detects it through a reverse proxy (headers X-Forwarded-Proto,
        X-Forwarded-Scheme, X-Forwarded-Ssl, Front-End-Https) or when SSO was
        configured with an https:// base_url and the request came addressed to its host.
        """
        proto = (self.headers.get("X-Forwarded-Proto") or "").lower().strip()
        if proto == "https":
            return True
        scheme = (self.headers.get("X-Forwarded-Scheme") or "").lower().strip()
        if scheme == "https":
            return True
        if (self.headers.get("X-Forwarded-Ssl") or "").lower().strip() == "on":
            return True
        if (self.headers.get("Front-End-Https") or "").lower().strip() == "on":
            return True
        try:
            cfg = self.sso_config()
            base = cfg.get("base_url") if isinstance(cfg, dict) else getattr(cfg, "base_url", "")
            base = str(base or "").strip()
            if self.sso_is_on() and base.lower().startswith("https://"):
                # Only for a request addressed to the public name. Whoever gets in through the
                # port published in plain HTTP (the way back when the identity provider is
                # down) would receive a cookie that the browser does not send back, and would
                # be left without a session.
                # Name AND port: that port is usually reached by the same name as the public
                # address, just with another number after it.
                public_url = urlparse(base)
                request = urlparse("//" + str(self.headers.get("Host") or ""))
                same_name = bool(public_url.hostname) and request.hostname == public_url.hostname
                return same_name and (request.port or 443) == (public_url.port or 443)
        except Exception:
            pass
        return False

    def handle_login(self) -> None:
        """Validates the form credential and issues the session cookie."""
        # Before counting: a page from another site, in the operator's browser, used up
        # their window and locked them out.
        if not boundary.same_origin(self.headers, browser=True):
            lang = self.resolve_language()
            self.respond_html(
                self.login_page(lang, translate("security.cross_origin", lang)),
                HTTPStatus.FORBIDDEN,
            )
            return
        address = self.client_ip()

        # Cap per window: what stops the script that tries a thousand passwords a minute.
        if not self.charge_attempt(address):
            return

        body = self.read_body()
        if body is None:
            return
        fields = legacy.current_fields("/login", parse_qs(body.decode("utf-8", "replace")))
        user = (fields.get("username") or [""])[0]
        password = (fields.get("password") or [""])[0]

        cfg = sso.load(self.prefs_path(), self.sso_base_dir())
        if not cfg.password_is_on():
            self.serve_login_page(translate("auth.password_disabled", self.resolve_language()))
            return

        # Captcha challenge to keep automated bots out.
        challenge = (fields.get("challenge") or [""])[0]
        answer = (fields.get("answer") or [""])[0]
        if challenge or protection.needs_challenge(address):
            if not protection.answer_matches(
                challenge, answer, protection.difficulty_for(address)
            ):
                protection.record_failure(address)
                legacy.log_login_failure(
                    get_logger(), "[LOGIN] challenge refused on the form, from %s", address)
                self.serve_login_page(translate("auth.challenge_failed", self.resolve_language()))
                return

        # The delay grows on each consecutive failure. It is server side: there is
        # nothing in the client to turn off.
        delay = protection.failure_delay(address)
        if delay:
            time.sleep(delay)

        # A sign-in started with the previous password must not issue a cookie signed
        # with the secret from after the change.
        with session.CREDENTIALS_LOCK:
            cookie = None
            if self.settings and self.settings.verify_credentials(user, password):
                recovery = self.settings.is_recovery_credential(user, password)
                principal = RECOVERY_USER if recovery else self.settings.get_local_user()
                # Bind the session to the account on the server. Refuse a changed account.
                if constant_time_equals(principal, user):
                    cookie = session.issue_session(principal, recovery=recovery)
        if cookie is None:
            # A single message for wrong user and wrong password: telling them apart tells
            # whoever is trying which half they already got right.
            protection.record_failure(address)
            legacy.log_login_failure(
                get_logger(), "[LOGIN] credential refused on the form, from %s", address)
            self.serve_login_page(translate("auth.login_failed", self.resolve_language()))
            return

        protection.clear_after_success(address)
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", "/")
        secure = self.is_secure_connection()
        self.send_header(
            "Set-Cookie", session.set_cookie_header(cookie, secure=secure)
        )
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def charge_attempt(self, address: str) -> bool:
        """Counts one attempt against the form cap. False when it already answered 429."""
        allowed, retry_after = protection.register_attempt(address)
        if allowed:
            return True
        if protection.just_went_over_the_cap(address):
            legacy.log_login_failure(
                get_logger(), "[LOGIN] attempt cap reached, from %s", address)
        self.send_429(retry_after)
        return False

    def handle_logout(self) -> None:
        """Ends the session on the server and erases the cookie. Basic Auth has no equivalent."""
        if not boundary.sign_out_allowed(self.command, self.headers):
            self.send_error(HTTPStatus.FORBIDDEN, "Sign-out refused: use the dashboard's button")
            return
        session.end_session(session.session_from_header(self.headers.get("Cookie", "")))
        self.authenticated_user = ""
        self.send_response(HTTPStatus.FOUND)
        self.send_header("Location", "/login?logout=1")
        secure = self.is_secure_connection()
        self.send_header("Set-Cookie", session.clear_cookie_header(secure=secure))
        self.send_header("Set-Cookie", session.clear_state_cookie_header(secure=secure))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        self.send_header("Pragma", "no-cache")
        self.send_header("Content-Length", "0")
        self.end_headers()

    # -- federated access ---------------------------------------------------
    #
    # The extra public routes, and all go through the SAME per-address cap as the
    # sign-in form: the trip to the provider and back happen without a session --
    # the session is what they exist to create.

    def sso_throttle(self) -> bool:
        """Applies the per-address cap. Returns True when it already answered 429."""
        return not self.charge_attempt(protection.sso_key(self.client_ip()))

    def refused_as_embed(self) -> bool:
        """Answers 403 when another site's page embeds a sign-in route; nothing is counted."""
        if not boundary.cross_site_embed(self.headers):
            return False
        self.send_error(HTTPStatus.FORBIDDEN, "Cross-site request refused")
        return True

    def record_sso_failure(self, reason: Any) -> None:
        """The reason goes to the internal log; the screen gets the generic message.

        Nothing that passes through here carries a credential: neither the `code`, nor
        the tokens, nor the client secret. What is recorded is the step that failed.
        """
        get_logger().warning("[SSO] flow refused: %s", reason)

    def refuse_sso(self) -> None:
        """A SINGLE message for every failure of the federated flow.

        Telling "state swapped" from "email not on the list" tells the attacker at
        which point of the flow they stopped. The local form, while local login is on,
        comes along: whoever has a password gets in even with the provider refusing.

        The state cookie is single-use: once the return is refused, it goes too, so
        that a second attempt with the same `state` finds nothing to compare with.
        """
        lang = self.resolve_language()
        body = self.login_page(lang, translate("sso.failed", lang), with_challenge=False)
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        secure = self.is_secure_connection()
        self.send_header("Set-Cookie", session.clear_state_cookie_header(secure=secure))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.write_body(body)

    def land_federated_session(self, email: str) -> None:
        """Issues the SAME signed cookie as the form and lands on "/".

        It is NOT a 302: in Chrome, a redirect chain started on another site does not
        carry the `SameSite=Strict` cookie on the next hop, and the operator would land
        on `/login` with a valid session in their pocket.

        The destination is ALWAYS "/". No return parameter becomes a destination, here
        or anywhere: that would be an authenticated open redirect.
        """
        lang = self.resolve_language()
        body = self.landing_page(lang)
        # The "sso:" prefix marks in the footer and the log who came in through the
        # federated door, without inventing a second form of session: it is the same cookie.
        get_logger().info("[SSO] session issued for a federated identity")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        secure = self.is_secure_connection()
        self.send_header(
            "Set-Cookie",
            session.set_cookie_header(
                session.issue_session(sso.FEDERATED_SESSION_PREFIX + email), secure=secure
            ),
        )
        # The outbound cookie has done its job: single use.
        self.send_header("Set-Cookie", session.clear_state_cookie_header(secure=secure))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.write_body(body)

    def check_local_password(self, password: str) -> bool:
        """Checks the DASHBOARD password, never the federated identity of the session.

        Whoever came in through the identity provider has no local password -- and that
        is exactly why it is required to save the configuration: it is what a hijacked
        cookie does not deliver. The recovery credential always works, with the
        provider up or down: it is what saves whoever needs to DISABLE federated access
        and does not remember the dashboard password.
        """
        if not self.settings or not password:
            return False
        user = self.authenticated_user
        if not user or user.startswith(sso.FEDERATED_SESSION_PREFIX):
            # The federated session has no local account: the dashboard's one applies, not
            # the email of whoever came in.
            user = self.settings.get_local_user()
        if self.settings.verify_credentials(user, password):
            return True
        return self.settings.verify_credentials("admin", password)

    def sso_config(self) -> "sso.SSOConfig":
        """Federated access configuration, read once per request.

        The read is cheap but not free -- it is eleven keys in SQLite -- and the same
        request consults it in authentication, on the screen and in dispatch.
        """
        stored = getattr(self, "_sso_config_cache", None)
        if stored is None:
            if self.settings:
                stored = sso.load(self.prefs_path(), self.settings.get_sso_secret_path())
            else:
                stored = sso.SSOConfig(
                    disabled_in_env=sso.disabled_by_environment()
                )
            self._sso_config_cache = stored
        return stored

    def sso_is_on(self) -> bool:
        """Is a provider configured AND complete? This decides whether the routes exist."""
        return self.sso_config().is_on()

    def sso_base_dir(self) -> str:
        """Directory of the client secret: the same as the local credentials.

        Never $HOME as a shortcut -- the secret has to land in the data volume, or it
        disappears when the container is recreated and SSO turns itself off.
        """
        if not self.settings:
            return ""
        if hasattr(self.settings, "get_sso_secret_path"):
            return self.settings.get_sso_secret_path()
        return os.path.dirname(self.settings.get_auth_file_path())

    def landing_page(self, lang: str) -> bytes:
        """The intermediate screen that carries the freshly issued cookie."""
        return render_notice_page(
            translate("sso.entering", lang),
            translate("sso.entering_body", lang),
            meta_refresh="0;url=/", lang=lang,
        )

    def start_oidc(self) -> None:
        """Start PKCE S256 and set a signed identifier for the pending login."""
        if self.refused_as_embed() or self.sso_throttle():
            return
        config = self.sso_config()
        if not config:
            self.refuse_sso()
            return
        cfg_obj = sso._config_from(config) if isinstance(config, dict) else config
        if not cfg_obj.oidc_is_on():
            self.refuse_sso()
            return
        try:
            document = sso.discover(cfg_obj.issuer)
        except sso.SSOFailure as error:
            # Broken discovery does not block local sign-in: the screen comes back with the
            # usual form.
            self.record_sso_failure(error)
            self.refuse_sso()
            return

        state = sso.new_flow_secret()
        nonce = sso.new_flow_secret()
        verifier = sso.new_verifier()
        self.send_response(HTTPStatus.FOUND)
        self.send_header(
            "Location", sso.authorization_url(document, cfg_obj, state, nonce, verifier)
        )
        secure = self.is_secure_connection()
        self.send_header(
            "Set-Cookie",
            session.set_state_cookie_header(
                session.issue_sso_state(state, nonce, verifier),
                secure=secure,
            ),
        )
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def receive_oidc(self) -> None:
        """Return from the provider. Validates EVERYTHING before issuing a session."""
        if self.refused_as_embed() or self.sso_throttle():
            return
        config = self.sso_config()
        if not config:
            self.refuse_sso()
            return
        cfg_obj = sso._config_from(config) if isinstance(config, dict) else config
        if not cfg_obj.oidc_is_on():
            self.refuse_sso()
            return

        query = parse_qs(urlparse(self.path).query)
        try:
            stored = session.read_sso_state(
                session.state_from_header(self.headers.get("Cookie", ""))
            )
            if not stored:
                raise sso.SSOFailure("return without an intact state cookie")
            # Single use, and consumed BEFORE any other check.
            if sso.state_already_used(stored["state"]):
                raise sso.SSOFailure("state already spent: repeated return")
            if not sso.same_text((query.get("state") or [""])[0], stored["state"]):
                raise sso.SSOFailure("query state differs from the pending login")
            if query.get("error"):
                raise sso.SSOFailure("the provider returned an error on the way back")
            code = (query.get("code") or [""])[0]
            if not code:
                raise sso.SSOFailure("return without code")

            document = sso.discover(cfg_obj.issuer)
            secret, _ = sso.read_secret(self.settings.get_sso_secret_path())
            tokens = sso.exchange_code(document, cfg_obj, secret, code, stored["verifier"])
            payload = sso.decode_payload(tokens["id_token"])
            sso.verify_id_token(payload, cfg_obj, stored["nonce"])
            userinfo = sso.fetch_userinfo(document, tokens["access_token"])
            email = sso.email_from_userinfo(userinfo, payload)
            if not sso.email_allowed(email, cfg_obj):
                raise sso.SSOFailure("email not on the allowed list")
        except sso.SSOFailure as error:
            self.record_sso_failure(error)
            self.refuse_sso()
            return

        protection.clear_after_success(protection.sso_key(self.client_ip()))
        self.land_federated_session(email)

    def start_saml(self) -> None:
        """AuthnRequest over the HTTP-Redirect binding, with the ID kept on the server."""
        if self.refused_as_embed() or self.sso_throttle():
            return
        config = self.sso_config()
        if not config:
            self.refuse_sso()
            return
        cfg_obj = sso._config_from(config) if isinstance(config, dict) else config
        if not cfg_obj.saml_is_on():
            self.refuse_sso()
            return
        identifier = sso.new_request_id()
        # On the SERVER, not in a cookie: the ACS is a POST coming from another site,
        # and `SameSite=Lax` does not travel on a cross-site POST.
        sso.register_pending(identifier)
        self.send_response(HTTPStatus.FOUND)
        self.send_header(
            "Location",
            sso.saml_redirect_url(cfg_obj, sso.build_authn_request(cfg_obj, identifier)),
        )
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def receive_saml(self) -> None:
        """ACS: receives the provider assertion and validates it before issuing a session.

        It does not go through the same-origin guard, and does not need to: by
        definition this POST comes from another site, and authenticity comes from the
        XML signature and `InResponseTo`, not from the Origin header.
        """
        if self.refused_as_embed() or self.sso_throttle():
            return
        config = self.sso_config()
        if not config:
            self.refuse_sso()
            return
        cfg_obj = sso._config_from(config) if isinstance(config, dict) else config
        if not cfg_obj.saml_is_on():
            self.refuse_sso()
            return

        # The body is read HERE, inside the handler -- never in dispatch, which runs
        # before any decision about who is on the other side.
        body = self.read_body()
        if body is None:
            return
        fields = parse_qs(body.decode("utf-8", errors="replace"))

        try:
            saml_response = (fields.get("SAMLResponse") or [""])[0]
            if not saml_response:
                raise sso.SSOFailure("POST to the ACS without SAMLResponse")
            identifier = sso.in_response_to(saml_response)
            if not sso.consume_pending(identifier):
                raise sso.SSOFailure("InResponseTo unknown, spent or expired")
            email = sso.process_saml_response(cfg_obj, saml_response, identifier)
            if not sso.email_allowed(email, cfg_obj):
                raise sso.SSOFailure("email not on the allowed list")
        except sso.SSOFailure as error:
            self.record_sso_failure(error)
            self.refuse_sso()
            return

        protection.clear_after_success(protection.sso_key(self.client_ip()))
        self.land_federated_session(email)

    def serve_saml_metadata(self) -> None:
        """Service description, served ONLY with a session.

        It does not grow the list of public routes: the operator downloads the file
        while authenticated and hands it to the provider, and there is no hurry at all
        in that.
        """
        config = self.sso_config()
        if not config:
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        cfg_obj = sso._config_from(config) if isinstance(config, dict) else config
        if not cfg_obj.saml_is_on():
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        try:
            body = sso.sp_metadata(cfg_obj).encode("utf-8")
        except sso.SSOFailure:
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/xml; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.end_headers()
        self.write_body(body)

    def handle_sso_settings(self, fields: Dict[str, List[str]]) -> None:
        """Writes the federated access configuration. Requires the current local password.

        Three locks, and all three are needed: session (from `do_POST`), same-origin
        guard (likewise) and the CURRENT LOCAL PASSWORD, asked here. The third exists
        because whoever hijacks an eight-hour session could point the dashboard at a
        hostile provider and put themselves on the allowed list -- permanent
        persistence gained with a stolen cookie.
        """
        lang = self.resolve_language()
        if not self.charge_attempt(self.client_ip()):
            return

        def field_name(name: str, default: str = "") -> str:
            vals = fields.get(name)
            if not vals:
                return default
            if "1" in vals:
                return "1"
            return (vals[-1] or "").strip()

        submitted_password = field_name("current_password") or field_name("local_password") or field_name("password")
        if not self.check_local_password(submitted_password):
            protection.record_failure(self.client_ip())
            self.redirect_to_dashboard("danger", translate("sso.wrong_password", lang))
            return

        if sso.disabled_by_environment():
            self.redirect_to_dashboard("warning", translate("sso.disabled_by_env", lang))
            return

        if field_name("disable"):
            sso.save(self.prefs_path(), {
                sso.KEY_PROVIDER: "",
                sso.KEY_OIDC_ENABLED: "0",
                sso.KEY_SAML_ENABLED: "0",
            })
            sso.forget_discoveries()
            self.redirect_to_dashboard("success", translate("sso.turned_off", lang))
            return

        enabled_val = field_name("enabled").lower()
        if "password_enabled" in fields:
            password_on = "1" if field_name("password_enabled") in ("1", "true", "on", "yes") else "0"
        else:
            password_on = "1"

        if "oidc_enabled" in fields:
            oidc_on = "1" if field_name("oidc_enabled") in ("1", "true", "on", "yes") else "0"
        elif enabled_val:
            oidc_on = "1" if enabled_val in ("oidc", "both", "all") else "0"
        else:
            oidc_on = "0"

        if "saml_enabled" in fields:
            saml_on = "1" if field_name("saml_enabled") in ("1", "true", "on", "yes") else "0"
        elif enabled_val:
            saml_on = "1" if enabled_val in ("saml", "both", "all") else "0"
        else:
            saml_on = "0"

        if enabled_val == "" and "oidc_enabled" not in fields and "saml_enabled" not in fields:
            oidc_on = "0"
            saml_on = "0"

        new_value = {
            "password_enabled": password_on,
            "oidc_enabled": oidc_on,
            "saml_enabled": saml_on,
            "base_url": field_name("base_url"),
            "issuer": field_name("issuer") or field_name("oidc_issuer"),
            "client_id": field_name("client_id") or field_name("oidc_client_id"),
            "scopes": field_name("scopes") or field_name("oidc_scopes") or sso.DEFAULT_SCOPES,
            "allowed_domains": field_name("allowed_domains"),
            "allowed_emails": field_name("allowed_emails"),
            "idp_entity_id": field_name("saml_idp_entity_id") or field_name("idp_entity_id"),
            "idp_sso_url": field_name("saml_idp_sso_url") or field_name("idp_sso_url"),
            "idp_cert": field_name("saml_idp_cert") or field_name("idp_cert"),
        }
        if oidc_on == "1" and saml_on == "1":
            new_value["enabled"] = "both"
        elif oidc_on == "1":
            new_value["enabled"] = "oidc"
        elif saml_on == "1":
            new_value["enabled"] = "saml"
        else:
            new_value["enabled"] = ""

        if new_value["enabled"] not in sso.PROVIDERS:
            self.redirect_to_dashboard("danger", translate("sso.save_failed", lang))
            return

        base_dir = self.sso_base_dir()
        new_secret = field_name("client_secret") or field_name("oidc_client_secret")
        if new_secret and not sso.secret_is_from_env():
            if not sso.write_secret(base_dir, new_secret):
                self.redirect_to_dashboard("danger", translate("sso.secret_failed", lang))
                return

        has_secret = bool(sso.read_secret(base_dir))
        if oidc_on == "1":
            problems = sso.config_problems(new_value, has_secret)
            if problems:
                self.redirect_to_dashboard(
                    "danger", " ".join(translate(key, lang) for key in problems)
                )
                return

        if saml_on == "1":
            problems = sso.saml_problems(new_value)
            if problems:
                self.redirect_to_dashboard(
                    "danger", " ".join(translate(key, lang) for key in problems)
                )
                return

        if password_on == "0" and oidc_on != "1" and saml_on != "1":
            self.redirect_to_dashboard("danger", translate("sso.at_least_one_auth", lang))
            return

        if not sso.save_config(self.prefs_path(), new_value):
            self.redirect_to_dashboard("danger", translate("sso.save_failed", lang))
            return

        sso.clear_discovery_cache()
        self._sso_config_cache = None
        get_logger().info("[SSO] configuration updated")
        self.redirect_to_dashboard("success", translate("sso.saved", lang))

    def handle_sso_test_oidc(self, body: bytes) -> None:
        if self.sso_throttle():
            return
        try:
            data = dict(json.loads(body.decode("utf-8", errors="replace")))
        except Exception:
            data = {}
        issuer = str(data.get("issuer") or "").strip()
        client_id = str(data.get("client_id") or "").strip()
        base_url = str(data.get("base_url") or "").strip()
        ok, msg = sso.check_oidc_connection(
            issuer, client_id, base_url=base_url, lang=self.resolve_language()
        )
        self.respond_json(
            json.dumps(legacy.connection_result(ok, msg), ensure_ascii=False).encode("utf-8")
        )

    def handle_sso_test_saml(self, body: bytes) -> None:
        if self.sso_throttle():
            return
        try:
            data = dict(json.loads(body.decode("utf-8", errors="replace")))
        except Exception:
            data = {}
        entity_id = str(data.get("saml_idp_entity_id") or data.get("idp_entity_id") or "").strip()
        sso_url = str(data.get("saml_idp_sso_url") or data.get("idp_sso_url") or "").strip()
        cert = str(data.get("saml_idp_cert") or data.get("idp_cert") or "").strip()
        base_url = str(data.get("base_url") or "").strip()
        ok, msg = sso.check_saml_connection(
            entity_id, sso_url, cert, base_url=base_url, lang=self.resolve_language()
        )
        self.respond_json(
            json.dumps(legacy.connection_result(ok, msg), ensure_ascii=False).encode("utf-8")
        )

    # -- preferences --------------------------------------------------------

    def prefs_path(self) -> str:
        """The synchronizer's own preferences database, never the gateway's."""
        return self.settings.get_prefs_path() if self.settings else ""

    def resolve_language(self) -> str:
        """Language in force: query param, browser cookie, SQLite, or default (English)."""
        query = parse_qs(urlparse(self.path).query)
        if "lang" in query and query["lang"]:
            lang = normalize_language(query["lang"][0])
            if lang in LANGUAGES:
                return lang
        cookie_header = self.headers.get("Cookie", "")
        for part in cookie_header.split(";"):
            part = part.strip()
            if part.startswith("rtksync_lang="):
                lang = normalize_language(part.split("=", 1)[1])
                if lang in LANGUAGES:
                    return lang
        if self.settings:
            return normalize_language(
                get_preference(self.prefs_path(), "language", DEFAULT_LANGUAGE)
            )
        return DEFAULT_LANGUAGE

    # -- actions ------------------------------------------------------------

    def invalidate_caches(self) -> None:
        """Discards what was memoized so the next rendering rereads everything.

        Without this, the gateway probe result would stay valid for up to
        GATEWAY_PROBE_TTL_SECONDS and the dashboard would show a state from before the
        action the operator just triggered.
        """
        with _gateway_probe_lock:
            _gateway_probe_cache.clear()

    def handle_dashboard_action(self, route: str, fields: Dict[str, List[str]]) -> None:
        """Runs a dashboard action and returns the operator to the rendered page."""
        if route == "/actions/refresh":
            # Only reloads the screen: clears what was memoized and goes back to the page,
            # which is built again on the server. What runs a cycle is "Sync now", which
            # points to /actions/cron -- two neighboring buttons that seemed to do the same
            # thing made the operator choose in the dark.
            self.invalidate_caches()
            self.redirect_to_dashboard(
                "info", translate("action.refreshed", self.resolve_language())
            )
        elif route == "/actions/cron":
            self.handle_cron_action()
        elif route == "/actions/language":
            self.handle_language(fields)
        elif route == "/actions/test-gateway":
            self.handle_gateway_test()
        elif route == "/actions/credentials":
            self.handle_credentials(fields)
        elif route == "/actions/sso":
            self.handle_sso_settings(fields)
        else:
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def handle_language(self, fields: Dict[str, List[str]]) -> None:
        """Stores the chosen language, issues the cookie, returns to the previous page or root."""
        chosen = normalize_language((fields.get("lang", [""])[0] or "").strip())
        if self.settings:
            set_preference(self.prefs_path(), "language", chosen)
        referer = self.headers.get("Referer", "")
        target = "/"
        if referer:
            try:
                parsed = urlparse(referer)
                # Rebuild only a dashboard query. A Referer must never supply
                # the redirect path or carry a callback code to another route.
                host = self.headers.get("Host", "").lower()
                if (parsed.path in ("/", "/index.html") and parsed.scheme in ("", "http", "https")
                        and (not parsed.netloc or parsed.netloc.lower() == host)):
                    query = parse_qs(parsed.query, max_num_fields=128)
                    for old, current in legacy.QUERY.items():
                        if old in query:
                            query.setdefault(current, query[old])
                    # Only the four grid page numbers persist across language changes.
                    pages = {}
                    for key in ("page_connections", "page_keys", "page_models", "page_combos"):
                        raw = query.get(key, [""])[0]
                        if re.fullmatch(r"[0-9]{1,9}", raw) and int(raw) > 0:
                            pages[key] = int(raw)
                    if pages:
                        target = "/?" + urlencode(pages)
            except ValueError:
                target = "/"

        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", target)
        self.send_header(
            "Set-Cookie",
            session.language_cookie_header(chosen, secure=self.is_secure_connection()),
        )
        self.send_header("Content-Length", "0")
        self.end_headers()

    def handle_cron_action(self) -> None:
        """Triggers the scheduler now, recording the run in its history.

        It is the ONLY route that runs a cycle on demand. A second route that did the
        same work outside the scheduler meant two buttons for one action, and the cycle
        triggered by the first did not show up in the history the screen displays.
        """
        lang = self.resolve_language()
        if not self.cron_scheduler:
            self.redirect_to_dashboard("warning", translate("cron.unavailable", lang))
            return
        try:
            entry = self.cron_scheduler.trigger_now() or {}
        except Exception as error:
            self.redirect_to_dashboard("danger", translate("cron.failed", lang, error=error))
            return
        # The cycle changes the gateway state: what was memoized before it would leave
        # the screen showing the world from before the click.
        self.invalidate_caches()
        # A cycle that failed inspected nothing worth counting: say why.
        if not entry.get("success", True) and entry.get("error"):
            reason = in_language(entry["error"], lang)
            self.redirect_to_dashboard("warning", translate("cron.failed", lang, error=reason))
            return
        self.redirect_to_dashboard(
            "success" if entry.get("success", True) else "warning",
            translate(
                "action.cron_ran",
                lang,
                duration=entry.get("durationMs", 0),
                inspected=entry.get("totalInspected", 0),
                # The field name still differs between the siblings -- `findingsCount` on one
                # side, `refreshedCount` on the other. Unifying it is a job for `cron.py`, not
                # for this place.
                findings=entry.get("findingsCount", entry.get("refreshedCount", 0)),
            ),
        )

    def handle_gateway_test(self) -> None:
        """Probes the gateway now, without waiting for the memoized result to expire."""
        lang = self.resolve_language()
        self.invalidate_caches()
        online = self.probe_gateway()
        self.redirect_to_dashboard(
            "success" if online else "danger",
            f'{translate("gateway.title", lang)}: '
            f'{"ONLINE" if online else translate("gateway.no_response", lang)}',
        )

    def save_credentials(self, user: str, password: str) -> bool:
        # A name the session would read as a single sign-on one (`sso:<email>`) would
        # be checked against the allowlist and refused on every request.
        if not sso.federated_session_still_valid(user, None):
            return False
        with session.CREDENTIALS_LOCK:
            if not self.settings or not self.settings.update_auth_credentials(user, password):
                return False
            session.invalidate_sessions()
            return True

    def requires_current_password(self) -> bool:
        """Changing the password asks for the current one in every session but recovery.

        The recovery credential is the "forgot my password": there is no email, and
        whoever has it already proved what the current password would prove. Whoever
        came in through Basic sent the password in this same request.
        """
        return self.current_session is not None and not self.current_session.recovery

    def current_password_matches(self, current_password: str, refusal: Callable[[], None]) -> bool:
        """True when the change can proceed; else it already answered (429 or `refusal`)."""
        if not self.requires_current_password():
            return True
        address = self.client_ip()
        if not self.charge_attempt(address):
            return False
        if self.check_local_password(current_password):
            protection.clear_after_success(address)
            return True
        protection.record_failure(address)
        legacy.log_login_failure(
            get_logger(), "[LOGIN] wrong current password on password change, from %s", address)
        refusal()
        return False

    def handle_credentials(self, fields: Dict[str, List[str]]) -> None:
        """Changes the dashboard user and password, with the full strength policy."""
        lang = self.resolve_language()
        user = (fields.get("user", [""])[0] or "").strip()
        password = (fields.get("password", [""])[0] or "").strip()

        # All broken rules at once: one per attempt would make the operator discover
        # the policy bit by bit.
        problems = self.settings.check_password_strength(password) if self.settings else []
        if problems:
            self.redirect_to_dashboard(
                "danger", " ".join(translate(key, lang) for key in problems)
            )
            return
        if self.settings and getattr(self.settings, "dashboard_auth_from_env", False):
            # The same text as the modal, without the markup: the notice is escaped before
            # going to the screen, and the <code> tags would show up raw there.
            self.redirect_to_dashboard("warning", strip_markup(translate("auth.env_managed", lang)))
            return
        if not self.current_password_matches(
            fields.get("current_password", [""])[0],
            lambda: self.redirect_to_dashboard("danger", translate("sso.wrong_password", lang)),
        ):
            return
        if self.save_credentials(user, password):
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header("Location", "/credentials-updated")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.redirect_to_dashboard("danger", translate("auth.save_failed", lang))

    # -- gateway ------------------------------------------------------------

    def probe_gateway(self) -> bool:
        """Probes the gateway with a cache: the result lasts GATEWAY_PROBE_TTL_SECONDS.

        The one asking the question is `gateway.py`, which knows the address and what
        counts as "responded" in THIS gateway. Only the cache stays here -- and it is
        common to all three, because /healthz is called every 15s by Docker and without
        a cache each call would pay for an outbound request of up to 3s, blowing the
        probe timeout.
        """
        target = self.gateway_url()
        if not target:
            return True

        now = time.time()
        with _gateway_probe_lock:
            measured_at, result = _gateway_probe_cache.get(target, (0.0, None))
            if result is not None and (now - measured_at) < GATEWAY_PROBE_TTL_SECONDS:
                return result

        start = time.time()
        responded = self.check_gateway_reachable(target)
        _gateway_probe_measures.setdefault(target, {})["latencyMs"] = int((time.time() - start) * 1000)

        with _gateway_probe_lock:
            _gateway_probe_cache[target] = (time.time(), responded)
        return responded

    def gateway_url(self) -> str:
        """Address of the gateway this dashboard watches."""
        target = getattr(self.engine.client, "base_url", "") if self.engine else ""
        return target or (self.settings.litellm_url if self.settings else "")

    def check_gateway_reachable(self, target: str) -> bool:
        """Asks `gateway.py` whether the gateway responded. The rule is its own."""
        try:
            return bool(self.engine and self.engine.client.health())
        except Exception:
            return False

    def db_counts(self) -> Dict[str, int]:
        """This sibling has no database of its own: the state lives in the gateway."""
        return {}

    # -- rendering ----------------------------------------------------------

    @classmethod
    def execute_cycle(cls) -> Dict[str, Any]:
        """Runs a cycle, stores the result and discards the memoized probe.

        The scheduler receives this function, not `engine.sync_all`: the screen reads
        this memory. A probe stored before the cycle can contradict it, and
        `/healthz` stayed at 200 for 30 s with the key refused.
        """
        with cls._lock:
            cls.last_cycle = cls.engine.sync_all() if cls.engine else {}
            with _gateway_probe_lock:
                _gateway_probe_cache.clear()
            return cls.last_cycle

    def run_cycle(self) -> Dict[str, Any]:
        return DashboardHandler.execute_cycle()

    def collect_dashboard_state(self) -> Dict[str, Any]:
        """Reads all the page needs. Runs server-side: the master key never leaves here."""
        state = DashboardHandler.last_cycle or self.run_cycle()

        keys: List[Any] = []
        models: List[Any] = []
        combos: List[Dict[str, Any]] = []
        team_aliases: Dict[str, str] = {}
        catalog_state = "ok"
        live: Dict[str, int] = {}  # totals of the tables that could be read now
        if self.engine:
            try:
                keys = [VirtualKeyRecord(k) for k in self.engine.client.list_keys()]
                live["keys"] = len(keys)
            except Exception:
                keys = []
            try:
                models = [RegisteredModelRecord(m) for m in self.engine.client.list_models()]
            except Exception:
                # An empty list with no reason made the screen say the gateway had responded
                # -- exactly when it had not.
                models = []
                catalog_state = "unreachable"
            # The team alias does NOT come in /key/list (the field exists in the
            # serialization and always arrives null). The only source is /team/list, and
            # that is why this read exists: without it the table would show the raw UUID
            # next to a limit finding that quotes the alias.
            try:
                team_aliases = {
                    str(t["team_id"]): str(t.get("team_alias") or t["team_id"])
                    for t in self.engine.client.list_teams()
                    if t.get("team_id")
                }
                live["teams"] = len(team_aliases)
            except Exception:
                # An unavailable route must not take the page down: without the map the cell
                # falls back to the UUID, which is the previous behavior.
                team_aliases = {}
            # Resilience combos = the router fallbacks. An old gateway does not have
            # `/router/settings`, and the client already returns empty in that case; the
            # `except` covers the rest (a client without the method, the network dropping
            # halfway) so that the card stays empty instead of disappearing.
            try:
                combos = fallback_combos(self.engine.client.router_settings())
                live["combos"] = len(combos)
            except Exception:
                combos = []

        details = state.get("details") or []
        # The model state only exists when live validation is on; the table shows a
        # dash where there was no verdict, instead of making one up.
        model_states = {
            d.get("model_id") or d.get("name"): d.get("status")
            for d in details
            if d.get("kind") == "model" and d.get("status")
        }

        online = self.probe_gateway()
        measured = _gateway_probe_measures.get(self.gateway_url(), {})

        return {
            # Connections have no route of their own in the gateway: they ARE the
            # destinations declared by the models, grouped by (provider, api_base).
            "connections": group_connections(models),
            "combos": combos,
            "keys": keys,
            "models": models,
            "modelsState": catalog_state,
            "unread": {"keys", "combos"}.difference(live) if self.engine else set(),
            "team_aliases": team_aliases,
            "model_states": model_states,
            "findings": [d for d in details if d.get("kind") == "limit"],
            "counters": card_counters(state, live),
            "cron": self.cron_scheduler.get_status() if self.cron_scheduler else {"active": False},
            "gateway": {
                "url": self.gateway_url(),
                "online": online,
                "statusCode": measured.get("statusCode", 200) if online else 0,
                "latencyMs": measured.get("latencyMs", 0),
            },
        }

    def serve_dashboard(self, query: Dict[str, List[str]]) -> None:
        """Renders the whole page on the server, with the data already embedded."""
        state = localized(self.collect_dashboard_state(), self.resolve_language())

        flash = None
        notice = (query.get("notice", [""])[0] or "").strip()
        if notice:
            flash = {"message": notice, "tone": (query.get("tone", ["info"])[0] or "info").strip()}

        current_user, is_default, auth_from_env, refresh_margin = "admin", False, False, 900
        if self.settings:
            current_user = self.authenticated_user or self.settings.dashboard_user
            is_default = self.settings.is_default_password()
            auth_from_env = getattr(self.settings, "dashboard_auth_from_env", False)
            refresh_margin = self.settings.refresh_margin

        content = render_dashboard(
            keys=state["keys"],
            models=state["models"],
            connections=state.get("connections") or [],
            combos=state.get("combos") or [],
            team_aliases=state.get("team_aliases") or {},
            model_states=state["model_states"],
            models_state=state.get("modelsState", "ok"),
            unread=state.get("unread", ()),
            findings=state["findings"],
            counters=state["counters"],
            cron=state["cron"],
            proxy=state["gateway"],
            current_user=current_user,
            is_default_password=is_default,
            refresh_margin=refresh_margin,
            auth_from_env=auth_from_env,
            asks_current_password=self.requires_current_password(),
            flash=flash,
            query=query,
            lang=self.resolve_language(),
            sso=self.sso_config(),
        ).encode("utf-8")

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        # The page carries live data: it must never come from the browser cache.
        self.send_header("Cache-Control", "no-store, must-revalidate")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.write_body(content)

    def serve_api_status(self) -> None:
        """Explicit projection: only the fields the dashboard really consumes.

        No token, no provider key -- only counts.
        """
        state = DashboardHandler.last_cycle or {}
        payload = {
            "status": "online",
            "gatewayReachable": self.probe_gateway() if self.gateway_url() else None,
            "gatewayUrl": self.gateway_url(),
            "currentUser": self.authenticated_user or "admin",
            "isDefaultPassword": self.settings.is_default_password() if self.settings else False,
            "timestamp": state.get("timestamp"),
            **status_counters(state),
            "summary": state.get("summary", {}),
        }
        self.respond_json(json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"))


def start_web(settings: Settings, engine: Any) -> QuietThreadingHTTPServer:
    """Starts the dashboard on its own thread and returns the server.

    The scheduler is always created, even with `CRON_ENABLED=0`: only then does the
    "Sync now" button keep working and the history exist to be read. What the flag
    controls is the automatic loop, not the existence of the scheduler.
    """
    DashboardHandler.settings = settings
    DashboardHandler.engine = engine

    scheduler = CronScheduler(
        sync_callback=DashboardHandler.execute_cycle,
        interval_seconds=settings.cron_interval,
        name=f"{PRODUCT_NAME}-CronScheduler",
    )
    DashboardHandler.cron_scheduler = scheduler

    server = QuietThreadingHTTPServer((settings.web_host, settings.web_port), DashboardHandler)
    # Attached to the server so that whoever shuts it down (CLI, test) can also
    # stop the scheduler: the two share one lifecycle.
    server.cron_scheduler = scheduler
    # The dashboard cycle stays reachable from outside: with the scheduler off
    # (`CRON_ENABLED=0`) the CLI loop runs the cycles, and calling `engine.sync_all`
    # there would leave the screen stuck on the first result.
    server.execute_cycle = DashboardHandler.execute_cycle
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    # After the bind: if the port is taken, `start_web` raises and nobody is left
    # with an orphan scheduler inspecting the gateway in the background.
    if settings.cron_enabled:
        scheduler.start()
    return server

