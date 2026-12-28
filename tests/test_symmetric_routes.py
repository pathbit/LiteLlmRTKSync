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
    "/": "the home screen",
    "/login": "the form of our own, which replaced Basic Auth",
    "/logout": "really sign out, clearing the session",
    "/healthz": "the probe that compose uses",
    "/robots.txt": "prevent indexing",
    "/favicon.ico": "the tab icon -- answers 204, because the real icon is\n                     a data URI embedded in the HTML",
    "/sso/oidc/start": "the trip to the OIDC provider",
    "/sso/oidc/callback": "the return from the OIDC provider",
    "/sso/saml/start": "the trip to the SAML2 provider",
    "/sso/saml/acs": "the Assertion Consumer Service, the SAML2 return",
    "/sso/saml/metadata": "the metadata that the SAML2 provider consumes",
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
        self.assertIsNotNone(self.my_package, "this repository has no src/<package>/identity.py")
        self.my_routes = routes_of(self.my_package / "web.py")

    def test_serves_every_required_route(self):
        for route, reason in sorted(REQUIRED_ROUTES.items()):
            with self.subTest(route=route):
                self.assertTrue(
                    route in self.my_routes or covered_by_prefix(route, self.my_routes),
                    f"{route} is not served here -- it exists for: {reason}. If the "
                    f"code behind it is already in the repository and only the "
                    f"route is missing, the product has the feature and no door to "
                    f"it: that is what happened with SAML2.",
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
                    f"the routes diverge from {sibling}.\n"
                    f"  only in {ROOT.name}: {only_mine}\n"
                    f"  only in {sibling}: {only_theirs}\n"
                    "A route that exists in one and not in the other separates the products without "
                    "breaking anything -- that is how symmetry disappears without anyone seeing.",
                )


if __name__ == "__main__":
    unittest.main()
