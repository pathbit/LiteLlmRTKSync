"""The three dashboards serve exactly the same routes.

A route that exists in one sibling and not in the others is the quietest way for
the three to drift apart: nothing breaks, the suite stays green, and the
difference only shows up when someone follows the documentation of one product
while using another.

It really happened with SAML: the implementation was ported to the `sso.py` of
all three -- the functions `saml_available`, `saml_redirect_url` and
`process_saml_response` exist in every one -- but the `/sso/saml/*` routes stayed
only in LiteLlmRTKSync. Result: two products with all the federation code and no
door to get into it. `sso.py` converged, `web.py` did not, and no test noticed.

This test reads the set of routes declared by each `web.py` and requires the
three to be equal. It does not run the server: it compares the contract, which is
what diverges.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SIBLINGS = ("9RTKSync", "OmniRTKSync", "LiteLlmRTKSync")

# Routes the product MUST serve, regardless of the gateway behind it. The ones
# that some explicit request created go in here -- so the test also documents
# why each one exists.
REQUIRED_ROUTES = {
    "/": "a tela inicial",
    "/login": "o formulário próprio, que substituiu o Basic Auth",
    "/logout": "sair de verdade, limpando a sessão",
    "/healthz": "a sonda que o compose usa",
    "/robots.txt": "inibir indexação",
    "/favicon.ico": "o ícone da aba -- responde 204, porque o ícone real é\n                     um data URI embutido no HTML",
    "/sso/oidc/start": "a ida ao provedor OIDC",
    "/sso/oidc/callback": "a volta do provedor OIDC",
    "/sso/saml/start": "a ida ao provedor SAML2",
    "/sso/saml/acs": "o Assertion Consumer Service, a volta do SAML2",
    "/sso/saml/metadata": "o metadata que o provedor SAML2 consome",
}


def package_of(root):
    origin = root / "src"
    if not origin.is_dir():
        return None
    for candidate in sorted(origin.iterdir()):
        if (candidate / "identity.py").is_file():
            return candidate
    return None


def routes_of(web_path):
    """The routes the server declares, without running it.

    It reads only where a route is DECLARED -- the `KNOWN_ROUTES` set and the path
    comparisons in the dispatch. Picking up any `"/..."` literal of the file was
    fragile: a CDN URL in a docstring or a `log("access to /logs denied")` would
    become a route, and the test would report a divergence that does not exist.
    """
    text = web_path.read_text(encoding="utf-8")
    routes = set()

    # 1. The declared set, which is what decides between serving and returning 404.
    block = re.search(r"KNOWN_ROUTES\s*=\s*\{(.*?)\}", text, re.S)
    if block:
        routes |= set(re.findall(r'"(/[a-z0-9/_.-]*)"', block.group(1)))

    # 2. The dispatch: `if path == "/x"` / `elif self.path == "/x"` and the
    #    startswith that handles a whole family.
    routes |= set(re.findall(r'path\s*==\s*"(/[a-z0-9/_.-]*)"', text))
    routes |= set(re.findall(r'startswith\(\s*"(/[a-z0-9/_.-]*)"', text))

    # 3. The declared prefixes cover everything below them.
    block = re.search(r"KNOWN_PREFIXES\s*=\s*\((.*?)\)", text, re.S)
    if block:
        routes |= set(re.findall(r'"(/[a-z0-9/_.-]*)"', block.group(1)))

    return routes


def covered_by_prefix(route, routes):
    """A route served by a declared prefix counts as served."""
    return any(p.endswith("/") and route.startswith(p) for p in routes)


class AllThreeServeTheSameRoutes(unittest.TestCase):
    def setUp(self):
        self.my_package = package_of(ROOT)
        self.assertIsNotNone(self.my_package, "este repositório não tem src/<pacote>/identity.py")
        self.my_routes = routes_of(self.my_package / "web.py")

    def test_serves_every_required_route(self):
        for route, reason in sorted(REQUIRED_ROUTES.items()):
            with self.subTest(route=route):
                self.assertTrue(
                    route in self.my_routes or covered_by_prefix(route, self.my_routes),
                    f"{route} não é servida aqui -- ela existe para {reason}. Se o "
                    f"código por trás dela já está no repositório e só falta a "
                    f"rota, o produto tem a funcionalidade e nenhuma porta para "
                    f"ela: foi o que aconteceu com o SAML2.",
                )

    def test_no_sibling_serves_a_route_others_lack(self):
        """Symmetry in both directions: a route left over is divergence too."""
        for sibling in SIBLINGS:
            sibling_root = ROOT.parent / sibling
            if sibling_root.resolve() == ROOT or not sibling_root.is_dir():
                continue
            sibling_package = package_of(sibling_root)
            if sibling_package is None:
                continue
            with self.subTest(sibling=sibling):
                theirs = routes_of(sibling_package / "web.py")
                only_mine = sorted(self.my_routes - theirs)
                only_theirs = sorted(theirs - self.my_routes)
                self.assertEqual(
                    (only_mine, only_theirs), ([], []),
                    f"as rotas divergem de {sibling}.\n"
                    f"  só em {ROOT.name}: {only_mine}\n"
                    f"  só em {sibling}: {only_theirs}\n"
                    "Rota que existe num e não no outro separa os produtos sem "
                    "quebrar nada -- é assim que a simetria some sem ninguém ver.",
                )


if __name__ == "__main__":
    unittest.main()
