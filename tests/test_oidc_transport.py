"""OIDC address policy tested without any external requests."""
import http.client
import io
import os
import socket
import ssl
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from litellm_rtksync import oidc_transport as transport


class ProviderNetworkPolicy(unittest.TestCase):
    def test_private_origin_must_match_exactly(self):
        origins = "https://idp.internal:8443, http://127.0.0.1:9010"
        with patch.dict(os.environ, {"OIDC_PRIVATE_ORIGINS": origins}):
            for origin, expected in (
                ("https://idp.internal:8443", True), ("http://127.0.0.1:9010", True),
                ("https://idp.internal", False), ("http://127.0.0.1:9011", False),
                ("https://idp.internal.example:8443", False),
            ):
                self.assertIs(transport._trusted(urlsplit(origin + "/realm")), expected)

    def test_invalid_provider_urls(self):
        for url in ("https:///missing", "https://user@idp.test", "https://idp.test:65536",
                    "https://[invalid", "http://idp.test", "https://idp.test\n/path",
                    "https://idp.test%2f", "https://idp.test\\path"):
            self.assertFalse(transport.secure_url(url), url)

    def test_no_socket_created_for_unapproved_or_mixed_answers(self):
        for address in ("10.0.0.9", "127.0.0.1", "169.254.1.1", "::1", "::ffff:127.0.0.1",
                        "fe80::1", "fc00::1", "224.0.0.1", "0.0.0.0", "64:ff9b::a00:1"):
            answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (host, 443))
                       for host in ("8.8.8.8", address)]
            with patch.object(socket, "getaddrinfo", return_value=answers), patch.object(socket, "socket") as dial:
                with self.assertRaises(OSError):
                    transport._connect("idp.test", 443, 1, False)
                dial.assert_not_called()

    def test_connect_uses_the_checked_address_and_original_tls_name(self):
        answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))]
        with patch.object(socket, "getaddrinfo", return_value=answers) as resolve, \
                patch.object(socket, "socket") as dial, patch.object(transport.ssl, "create_default_context") as tls:
            parts = urlsplit("https://idp.test/realm")
            transport._ProviderConnection(parts, 3, False).connect()
            resolve.assert_called_once_with("idp.test", 443, type=socket.SOCK_STREAM)
            dial.return_value.connect.assert_called_once_with(("8.8.8.8", 443))
            self.assertEqual(tls.return_value.minimum_version, ssl.TLSVersion.TLSv1_2)
            tls.return_value.wrap_socket.assert_called_once_with(dial.return_value, server_hostname="idp.test")

    def test_body_size_and_completeness(self):
        self.assertEqual(transport.read_document(io.BytesIO(b"{}")), b"{}")
        with self.assertRaises(http.client.HTTPException):
            transport.read_document(io.BytesIO(b" " * (1024 * 1024 + 1)))
        partial = io.BytesIO(b"{}")
        partial.length = 8
        with self.assertRaises(http.client.IncompleteRead):
            transport.read_document(partial)

    def test_localhost_must_stay_local_even_when_approved(self):
        answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 8080))]
        with patch.object(socket, "getaddrinfo", return_value=answers), patch.object(socket, "socket") as dial:
            with self.assertRaises(OSError):
                transport._connect("localhost", 8080, 1, True)
            dial.assert_not_called()
