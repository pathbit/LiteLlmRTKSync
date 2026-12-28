"""Os três painéis servem exatamente as mesmas rotas.

Uma rota que existe num irmão e não nos outros é o jeito mais silencioso de os
três se separarem: nada quebra, a suíte fica verde, e a diferença só aparece
quando alguém segue a documentação de um produto usando o outro.

Aconteceu de verdade com o SAML: a implementação foi portada para o `sso.py` dos
três -- as funções `saml_disponivel`, `url_de_ida_saml` e `processa_resposta_saml`
existem em todos -- mas as rotas `/sso/saml/*` ficaram só no LiteLlmRTKSync.
Resultado: dois produtos com o código de federação inteiro e nenhuma porta para
entrar nele. O `sso.py` convergiu, o `web.py` não, e nenhum teste percebeu.

Este teste lê o conjunto de rotas declarado por cada `web.py` e exige que os três
sejam iguais. Ele não roda o servidor: compara o contrato, que é o que diverge.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SIBLINGS = ("9RTKSync", "OmniRTKSync", "LiteLlmRTKSync")

# Rotas que o produto TEM de servir, independentemente do gateway por trás.
# Entram aqui as que algum pedido explícito criou -- assim o teste também
# documenta por que cada uma existe.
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
    """As rotas que o servidor declara, sem rodá-lo.

    Lê só onde rota é DECLARADA -- o conjunto `KNOWN_ROUTES` e as comparações
    de caminho no despacho. Pegar qualquer literal `"/..."` do arquivo era
    frágil: uma URL de CDN numa docstring ou um `log("acesso a /logs negado")`
    viraria rota, e o teste acusaria divergência que não existe.
    """
    text = web_path.read_text(encoding="utf-8")
    routes = set()

    # 1. O conjunto declarado, que é o que decide entre servir e devolver 404.
    block = re.search(r"KNOWN_ROUTES\s*=\s*\{(.*?)\}", text, re.S)
    if block:
        routes |= set(re.findall(r'"(/[a-z0-9/_.-]*)"', block.group(1)))

    # 2. O despacho: `if caminho == "/x"` / `elif self.path == "/x"` e o
    #    startswith que trata uma família inteira.
    routes |= set(re.findall(r'path\s*==\s*"(/[a-z0-9/_.-]*)"', text))
    routes |= set(re.findall(r'startswith\(\s*"(/[a-z0-9/_.-]*)"', text))

    # 3. Os prefixos declarados cobrem tudo abaixo deles.
    block = re.search(r"KNOWN_PREFIXES\s*=\s*\((.*?)\)", text, re.S)
    if block:
        routes |= set(re.findall(r'"(/[a-z0-9/_.-]*)"', block.group(1)))

    return routes


def covered_by_prefix(route, routes):
    """Uma rota servida por um prefixo declarado conta como servida."""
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
        """Simetria nos dois sentidos: sobrar rota também é divergir."""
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
