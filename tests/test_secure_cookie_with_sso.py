"""With federated access on `https://`, a request made to the public host counts as secure.

That is what puts `Secure` on the session cookie when there is no reverse proxy
announcing HTTPS. Only for a request addressed to the host of `base_url`:
whoever comes in through the port published in plain HTTP (the way back when the
identity provider is down) needs a cookie the browser sends back. The rule is the
same line of `web.py` in the three siblings, but the federated access
configuration does not have the same type in all of them: in the siblings it is a
dictionary, here it is an `SSOConfig` object. The line read only the dictionary;
with the object it raised, the `except` swallowed it and the cookie went out
without `Secure`.
"""

import unittest

from litellm_rtksync import sso, web


def configuration(base_url: str, enabled_case: bool = True) -> sso.SSOConfig:
    """Complete OIDC (provider, client, secret, allowlist), with the given base."""
    return sso.SSOConfig(
        provider="oidc" if enabled_case else "",
        oidc_enabled=enabled_case,
        base_url=base_url,
        issuer="https://idp.example",
        client_id="client",
        has_secret=True,
        domains=("example.com",),
    )


def handler(config, host: str = ""):
    """A handler with no request: only the Host header (when given) and the configuration."""
    h = web.DashboardHandler.__new__(web.DashboardHandler)
    h.headers = {"Host": host} if host else {}
    h.settings = None
    h._sso_config_cache = config
    return h


class TestSecureConnectionViaSso(unittest.TestCase):
    def test_a_request_to_the_public_host_of_an_https_base_url_is_secure(self):
        config = configuration("https://dashboard.example")
        self.assertTrue(config.is_on())
        for host in ("dashboard.example", "dashboard.example:443", "DASHBOARD.Example"):
            with self.subTest(host=host):
                self.assertTrue(handler(config, host).is_secure_connection())

    def test_a_request_to_another_host_keeps_a_cookie_the_browser_sends_back(self):
        """The port published in plain HTTP is the way back: `Secure` there would take the session away."""
        config = configuration("https://dashboard.example")
        for host in ("192.0.2.10:9093", "localhost:9093", "other.example", "dashboard.example.other", ""):
            with self.subTest(host=host):
                self.assertFalse(handler(config, host).is_secure_connection())

    def test_the_published_port_under_the_public_name_is_not_the_public_address(self):
        """The same name with the published port is plain HTTP: it is the most common way back."""
        config = configuration("https://dashboard.example")
        for host in ("dashboard.example:9093", "DASHBOARD.example:9093", "dashboard.example:80", "dashboard.example:port"):
            with self.subTest(host=host):
                self.assertFalse(handler(config, host).is_secure_connection())

    def test_a_public_address_with_its_own_port_is_matched_with_that_port(self):
        config = configuration("https://dashboard.example:8443")
        self.assertTrue(handler(config, "dashboard.example:8443").is_secure_connection())
        for host in ("dashboard.example", "dashboard.example:443", "dashboard.example:9093"):
            with self.subTest(host=host):
                self.assertFalse(handler(config, host).is_secure_connection())

    def test_a_plain_http_base_url_does_not(self):
        self.assertFalse(handler(configuration("http://dashboard.example"), "dashboard.example").is_secure_connection())

    def test_a_stored_https_address_with_single_sign_on_off_does_not(self):
        """Switched off, the dashboard is accessed as before; `Secure` over plain HTTP would drop the session."""
        config = configuration("https://dashboard.example", enabled_case=False)
        self.assertFalse(config.is_on())
        self.assertFalse(handler(config, "dashboard.example").is_secure_connection())

    def test_a_reverse_proxy_header_still_counts(self):
        h = handler(configuration("", enabled_case=False))
        h.headers = {"X-Forwarded-Proto": "https"}
        self.assertTrue(h.is_secure_connection())


if __name__ == "__main__":
    unittest.main()
