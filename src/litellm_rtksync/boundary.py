"""What arrives from the network, checked before any route.

Nothing here knows about passwords or sessions: it applies to any visitor -- how
many connections stay open, how long a request has to arrive, which names the
dashboard answers to, which origin a POST may come from and what the address is
of whoever sits on the other side of a proxy.
"""

import io
import ipaddress
import threading
import time
from http.server import ThreadingHTTPServer
from typing import Callable, Iterable, Optional, Tuple
from urllib.parse import urlsplit

from .logs import get_logger

# Connections served at the same time. Each one holds a thread and a descriptor,
# and the same process syncs: with no cap, silent connections exhausted both.
CONNECTION_CAP = 64

# Seconds for a request to arrive whole: line, headers and body. The socket
# timeout is per read, and one byte at a time held the connection.
REQUEST_DEADLINE = 60

_lock = threading.Lock()
_warned: set = set()


def should_warn(key: str, cap: int = 100) -> bool:
    """One log line per key, not one per request; the total is capped too."""
    with _lock:
        if key in _warned or len(_warned) >= cap:
            return False
        _warned.add(key)
        return True


class CappedServer(ThreadingHTTPServer):
    """Serves `limit` connections at a time; any extra one gets a 503 and is closed."""

    limit = CONNECTION_CAP

    def __init__(self, *args, **kwargs):
        self._slots = threading.BoundedSemaphore(self.limit)
        self._warned_at: Optional[float] = None
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            self._refuse_when_full(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def _refuse_when_full(self, request):
        now = time.monotonic()
        if self._warned_at is None or now - self._warned_at >= 60:
            self._warned_at = now
            get_logger().warning(
                "[DASHBOARD] %d connections open: the extra ones get a 503", self.limit
            )
        try:
            request.settimeout(1)
            request.sendall(
                b"HTTP/1.0 503 Service Unavailable\r\nRetry-After: 5\r\n"
                b"Content-Length: 0\r\nConnection: close\r\n\r\n"
            )
        except OSError:
            # The client may have disconnected before the 503. Still close the socket.
            pass
        self.shutdown_request(request)


class DeadlineReader(io.RawIOBase):
    """Reading from a socket that ends at a deadline, not only at a pause."""

    def __init__(self, connection, deadline: float, per_read: Optional[float]):
        self._connection = connection
        self._deadline = time.monotonic() + deadline
        self._per_read = per_read

    def readable(self) -> bool:
        return True

    def readinto(self, target) -> int:
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("the request did not arrive in full before the deadline")
        if self._per_read is not None:
            remaining = min(remaining, self._per_read)
        self._connection.settimeout(remaining)
        try:
            return self._connection.recv_into(target)
        finally:
            # The response is written with the usual timeout.
            self._connection.settimeout(self._per_read)


def same_origin(headers, *, browser: bool = False, with_session: bool = False) -> bool:
    """Did the POST come from this same origin?

    `browser`: it came in through a browser door (session or sign-in form).
    `with_session`: the cookie is what acts, and the browser attaches it by itself,
    so without proof of origin it does not pass.
    """
    origin = headers.get("Origin", "")
    site = headers.get("Sec-Fetch-Site", "")
    if origin == "null":
        return False
    # The browser writes `Sec-Fetch-Site` and the page cannot change it: on a browser
    # door it counts even if a proxy along the way swapped the `Host`.
    if browser and site == "same-origin":
        return True
    if origin:
        try:
            return urlsplit(origin).netloc == headers.get("Host", "")
        except ValueError:
            return False
    if site:
        return site in ("same-origin", "none")
    # A client with neither of them is a script, with nobody's session to use.
    return not with_session


def cross_site_embed(headers) -> bool:
    """A page of another site loading this address as an image, frame or script.

    Followed links are top-level documents and pass: an identity provider's app
    tile may point straight at the start of the flow.
    """
    return (
        headers.get("Sec-Fetch-Site", "") in ("cross-site", "same-site")
        and headers.get("Sec-Fetch-Dest", "") != "document"
    )


def sign_out_allowed(method: str, headers) -> bool:
    """Whether this request may end the session.

    The session cookie is SameSite=Strict and another port of this host is the
    same site, so the origin decides. A GET must also prove it: over plain HTTP
    to a LAN address a browser sends no Origin and no Sec-Fetch, and a page that
    hides its Referer cannot be told from a typed address.
    """
    if not same_origin(headers, browser=True):
        return False
    if method != "GET" or headers.get("Origin") or headers.get("Sec-Fetch-Site"):
        return True
    try:
        referer = urlsplit(headers.get("Referer", "")).netloc
    except ValueError:
        return False
    return bool(referer) and referer == headers.get("Host", "")


def host_name(value: str) -> str:
    """The name in a `Host` (or a URL), without port; "" when it cannot be read."""
    text = (value or "").strip()
    try:
        name = urlsplit(text if "//" in text else "//" + text).hostname or ""
    except ValueError:
        return ""
    return name.rstrip(".")


def parse_allowed_hosts(text: str) -> Tuple[str, ...]:
    """`ALLOWED_HOSTS`: comma-separated names. `*` accepts any."""
    names = []
    for part in (text or "").split(","):
        part = part.strip()
        if part:
            names.append("*" if part == "*" else host_name(part))
    return tuple(n for n in names if n)


def host_accepted(
    header: str,
    allowed: Iterable[str] = (),
    public_address: Optional[Callable[[], str]] = None,
) -> bool:
    """Does the dashboard answer to this `Host`?

    A page on an attacker's name that starts resolving to the dashboard (DNS
    rebinding) talks to it as if it were the same origin. So only these count: an IP
    address, a name without a dot (`localhost`, the service name in compose), the
    public name of federated sign-in and those in `ALLOWED_HOSTS`.
    """
    if not header:
        return True  # HTTP/1.0 client: a browser always sends the header
    name = host_name(header)
    if not name:
        return False
    if "." not in name or name.endswith(".localhost"):
        return True
    if "*" in allowed or name in allowed:
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        pass
    return public_address is not None and name == host_name(public_address())


def parse_trusted_proxies(text: str) -> tuple:
    """`TRUSTED_PROXIES`: comma-separated addresses or networks."""
    networks = []
    for part in (text or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            networks.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            raise ValueError(
                f"TRUSTED_PROXIES: {part!r} is not an IP address or a network "
                "(example: 172.18.0.2 or 172.18.0.0/16)"
            ) from None
    return tuple(networks)


def _parse_address(text: str):
    try:
        address = ipaddress.ip_address(text.strip())
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


def client_ip(
    peer: str, forwarded: Optional[Iterable[str]], proxies: tuple = ()
) -> str:
    """The address the throttle counts: `peer`, unless it is a listed proxy.

    Only then is `X-Forwarded-For` read, and what counts is the last hop that is not
    itself a proxy: whatever comes before it was written by the visitor. Anything
    that is not an address returns `peer`.
    """

    def is_proxy(address) -> bool:
        return any(address in network for network in proxies)

    origin = _parse_address(peer)
    if not proxies or origin is None or not is_proxy(origin):
        return peer
    for hop in reversed(",".join(forwarded or ()).split(",")):
        address = _parse_address(hop)
        if address is None:
            break
        if not is_proxy(address):
            return str(address)
    return peer
