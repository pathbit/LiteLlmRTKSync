"""Com acesso federado em `https://`, o pedido feito ao host público conta como seguro.

É isso que põe `Secure` no cookie de sessão quando não há proxy reverso
anunciando HTTPS. Só para o pedido endereçado ao host da `base_url`: quem entra
pela porta publicada em HTTP puro (o caminho de volta quando o provedor de
identidade está fora) precisa de um cookie que o navegador devolva. A regra é a mesma linha de `web.py` nos três irmãos, mas a
configuração do acesso federado não tem o mesmo tipo em todos: nos irmãos é um
dicionário, aqui é um objeto `ConfiguracaoSSO`. A linha lia só o dicionário;
com o objeto ela levantava, o `except` engolia e o cookie saía sem `Secure`.
"""

import unittest

from litellm_rtksync import sso, web


def configuration(base_url: str, enabled_case: bool = True) -> sso.SSOConfig:
    """OIDC completo (provedor, cliente, segredo, allowlist), com a base dada."""
    return sso.SSOConfig(
        provider="oidc" if enabled_case else "",
        oidc_enabled=enabled_case,
        base_url=base_url,
        issuer="https://idp.exemplo",
        client_id="cliente",
        has_secret=True,
        domains=("exemplo.com",),
    )


def handler(config, host: str = ""):
    """Um manipulador sem requisição: só o cabeçalho Host (quando dado) e a configuração."""
    h = web.DashboardHandler.__new__(web.DashboardHandler)
    h.headers = {"Host": host} if host else {}
    h.settings = None
    h._sso_config_cache = config
    return h


class TestSecureConnectionViaSso(unittest.TestCase):
    def test_a_request_to_the_public_host_of_an_https_base_url_is_secure(self):
        config = configuration("https://painel.exemplo")
        self.assertTrue(config.is_on())
        for host in ("painel.exemplo", "painel.exemplo:443", "PAINEL.Exemplo"):
            with self.subTest(host=host):
                self.assertTrue(handler(config, host).is_secure_connection())

    def test_a_request_to_another_host_keeps_a_cookie_the_browser_sends_back(self):
        """A porta publicada em HTTP puro é o caminho de volta: `Secure` ali tiraria a sessão."""
        config = configuration("https://painel.exemplo")
        for host in ("192.0.2.10:9093", "localhost:9093", "outro.exemplo", "painel.exemplo.outro", ""):
            with self.subTest(host=host):
                self.assertFalse(handler(config, host).is_secure_connection())

    def test_the_published_port_under_the_public_name_is_not_the_public_address(self):
        """O mesmo nome com a porta publicada é HTTP puro: é o caminho de volta mais comum."""
        config = configuration("https://painel.exemplo")
        for host in ("painel.exemplo:9093", "PAINEL.exemplo:9093", "painel.exemplo:80", "painel.exemplo:porta"):
            with self.subTest(host=host):
                self.assertFalse(handler(config, host).is_secure_connection())

    def test_a_public_address_with_its_own_port_is_matched_with_that_port(self):
        config = configuration("https://painel.exemplo:8443")
        self.assertTrue(handler(config, "painel.exemplo:8443").is_secure_connection())
        for host in ("painel.exemplo", "painel.exemplo:443", "painel.exemplo:9093"):
            with self.subTest(host=host):
                self.assertFalse(handler(config, host).is_secure_connection())

    def test_a_plain_http_base_url_does_not(self):
        self.assertFalse(handler(configuration("http://painel.exemplo"), "painel.exemplo").is_secure_connection())

    def test_a_stored_https_address_with_single_sign_on_off_does_not(self):
        """Desligado, o painel é acessado como antes; `Secure` em HTTP puro derrubaria a sessão."""
        config = configuration("https://painel.exemplo", enabled_case=False)
        self.assertFalse(config.is_on())
        self.assertFalse(handler(config, "painel.exemplo").is_secure_connection())

    def test_a_reverse_proxy_header_still_counts(self):
        h = handler(configuration("", enabled_case=False))
        h.headers = {"X-Forwarded-Proto": "https"}
        self.assertTrue(h.is_secure_connection())


if __name__ == "__main__":
    unittest.main()
