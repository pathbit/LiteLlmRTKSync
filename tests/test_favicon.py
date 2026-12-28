"""Toda página servida declara o ícone da aba.

`/favicon.ico` responde 401 atrás do Basic Auth, então o navegador não consegue
buscá-lo: sem um `<link rel="icon">` embutido, a aba fica com o quadrado
genérico. O painel é uma aba que o operador deixa aberta o dia inteiro, e três
abas genéricas lado a lado são indistinguíveis.

O ícone vai como data URI justamente por isso — não depende de requisição, e
por isso funciona também na página de erro, que é servida antes de qualquer
autenticação.
"""

import importlib
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
# O pacote é o único diretório sob src/ que declara identidade: descobri-lo
# em vez de escrever o nome mantém este teste igual nos três repositórios.
PACKAGE_DIR = next(
    p for p in sorted((ROOT / "src").iterdir()) if (p / "identity.py").is_file()
)
RENDER = PACKAGE_DIR / "render.py"


class EveryPageHasAnIcon(unittest.TestCase):
    def setUp(self):
        self.source = RENDER.read_text(encoding="utf-8")

    def test_the_icon_is_a_single_constant(self):
        """Duplicar o SVG em cada página é como as duas cópias divergem.

        A moldura (viewBox, rect, transform) é comum aos três painéis e mora
        aqui; o desenho e a cor vêm de identity.py. Por isso a constante é
        montada por concatenação, e não escrita de uma vez.
        """
        # re.M porque assertRegex usa re.search sem flags, e `^` sozinho só
        # casaria no primeiro caractere do arquivo.
        self.assertIsNotNone(
            re.search(r'^FAVICON = \(\n\s+"data:image/svg\+xml,', self.source, re.M),
            "o ícone tem de ser uma constante no topo do módulo",
        )

    def test_every_served_document_declares_the_icon(self):
        """Conta os <head> e exige um <link rel=icon> para cada um."""
        heads = self.source.count("<head>")
        icons = len(re.findall(r'<link rel="icon" href="\{FAVICON\}">', self.source))
        self.assertEqual(
            icons,
            heads,
            f"{heads} documentos servidos e {icons} declarações de ícone: "
            "a aba de algum deles fica com o ícone genérico",
        )

    def test_the_icon_needs_no_request(self):
        """Um href para arquivo seria buscado, e /favicon.ico responde 401."""
        module = importlib.import_module(f"{PACKAGE_DIR.name}.render")
        self.assertTrue(
            module.FAVICON.startswith("data:"),
            "o ícone precisa ser data URI: qualquer URL seria buscada e levaria 401",
        )


if __name__ == "__main__":
    unittest.main()
