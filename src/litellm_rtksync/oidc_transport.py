"""Direct OIDC requests with address checks at connection time."""

import http.client
import ipaddress
import os
import socket
import ssl
import urllib.error
import urllib.parse
from contextlib import contextmanager

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def secure_url(url):
    if not url or any(ord(c) <= 32 or ord(c) == 127 or c == "\\" for c in url):
        return False
    try:
        parts = urllib.parse.urlsplit(url)
        if not parts.hostname or parts.username is not None or "%" in parts.netloc or parts.port == 0:
            return False
        return parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in LOOPBACK)
    except ValueError:
        return False


def redirect_target(source, destination):
    if not secure_url(destination):
        return None
    if (urllib.parse.urlsplit(destination).hostname in LOOPBACK
            and urllib.parse.urlsplit(source).hostname not in LOOPBACK):
        return None
    return destination


def _trusted(parts):
    # Only the operator can opt in to a specific private origin. A dashboard
    # setting, discovery document or redirect cannot grant network access.
    origins = os.environ.get("OIDC_PRIVATE_ORIGINS", "").split(",")
    return f"{parts.scheme}://{parts.netloc}".lower() in {
        entry.strip().rstrip("/").lower() for entry in origins if entry.strip()
    }


def _public(address):
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        elif ip.sixtofour or ip.teredo or ip in ipaddress.ip_network("64:ff9b::/96"):
            return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


def _connect(host, port, timeout, private):
    # Resolve once and connect to the checked sockaddr, keeping the original
    # host for the Host header, SNI and certificate verification.
    answers = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if not answers or (not private and not all(_public(row[4][0]) for row in answers)):
        raise OSError("Private OIDC destination requires an approved origin")
    if host in LOOPBACK and not all(ipaddress.ip_address(row[4][0]).is_loopback for row in answers):
        raise OSError("Loopback provider resolved outside loopback")
    for family, kind, protocol, _, address in answers:
        sock = socket.socket(family, kind, protocol)
        try:
            sock.settimeout(timeout)
            sock.connect(address)
            return sock
        except OSError as error:
            sock.close()
            last = error
    raise last


class _ProviderConnection(http.client.HTTPConnection):
    def __init__(self, parts, timeout, private):
        self.tls = parts.scheme == "https"
        self.default_port = 443 if self.tls else 80
        self.private = private
        super().__init__(parts.hostname, parts.port or self.default_port, timeout=timeout)

    def connect(self):
        sock = _connect(self.host, self.port, self.timeout, self.private)
        try:
            if self.tls:
                context = ssl.create_default_context()
                context.minimum_version = ssl.TLSVersion.TLSv1_2
                self.sock = context.wrap_socket(sock, server_hostname=self.host)
            else:
                self.sock = sock
        except Exception:
            sock.close()
            raise


def read_document(response):
    limit = 1024 * 1024
    body = response.read(limit + 1)
    if len(body) > limit:
        raise http.client.HTTPException("OIDC response exceeds 1 MiB")
    # Bounded HTTPResponse.read can return quietly before Content-Length.
    remaining = getattr(response, "length", None)
    if remaining:
        raise http.client.IncompleteRead(body, remaining)
    return body


@contextmanager
def open_provider(request, timeout):
    url, data, headers = request
    private = True
    for hop in range(6):
        if not secure_url(url):
            raise ValueError("Invalid OIDC URL")
        parts = urllib.parse.urlsplit(url)
        private = private and _trusted(parts)
        connection = _ProviderConnection(parts, timeout, private)
        try:
            target = urllib.parse.urlunsplit(("", "", parts.path or "/", parts.query, ""))
            connection.request("GET" if data is None else "POST", target, data, headers)
            with connection.getresponse() as response:
                if 200 <= response.status < 300:
                    yield response
                    return
                location = response.getheader("Location")
                # Only unauthenticated discovery GETs may follow redirects.
                if (data is None and not headers and hop < 5 and location
                        and response.status in (301, 302, 303, 307, 308)):
                    destination = redirect_target(url, urllib.parse.urljoin(url, location))
                    if destination:
                        url = destination
                        continue
                raise urllib.error.HTTPError(url, response.status, "OIDC provider error", response.headers, None)
        finally:
            connection.close()
