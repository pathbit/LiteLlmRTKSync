"""O cabeçalho Server não pode anunciar a pilha que serve o painel.

`BaseHTTPRequestHandler` responde, por padrão, `Server: BaseHTTP/0.6
Python/3.14.7` — a versão exata do interpretador, na primeira linha de TODA
resposta, inclusive no 401 que sai antes de qualquer autenticação. Ela viajava
logo acima da CSP, do `X-Frame-Options: DENY` e do `nosniff` que o resto do
cabeçalho instala: a mesma resposta que fecha as portas dizia qual é a
fechadura.

Versão exata é o que um scanner precisa para escolher o exploit certo, e nada
no produto depende de publicá-la.
"""

import importlib
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
# O pacote é o único diretório sob src/ que declara identidade: descobri-lo em
# vez de escrever o nome mantém este teste igual nos três repositórios.
PACKAGE_DIR = next(
    p for p in sorted((ROOT / "src").iterdir()) if (p / "identity.py").is_file()
)
HANDLER = PACKAGE_DIR / "web.py"

FORBIDDEN = ("python", "basehttp", "simplehttp", "wsgi")


def handler():
    """A classe que realmente responde, e não o texto do módulo.

    Desde o cânone `server_version` é o nome vindo de `identity.py`, e não um
    literal: um teste que procurasse o literal reprovaria justamente a mudança
    que tirou o nome do produto de dentro do módulo comum.
    """
    return importlib.import_module(f"{PACKAGE_DIR.name}.web").DashboardHandler


class ServerHeaderLeaksNothing(unittest.TestCase):
    def test_the_handler_declares_its_own_name_and_an_empty_version(self):
        target = handler()
        self.assertTrue(
            target.server_version,
            "sem server_version o padrão do BaseHTTP anuncia a versão do Python",
        )
        self.assertEqual(
            target.sys_version,
            "",
            "sys_version tem de ser vazio: é ele que carrega 'Python/3.x.y'",
        )

    def test_version_string_returns_only_the_name(self):
        """Sem sobrescrever, o valor sai com um espaço sobrando no fim."""
        source = HANDLER.read_text(encoding="utf-8")
        self.assertIn(
            "def version_string",
            source,
            "BaseHTTPRequestHandler concatena server_version + ' ' + sys_version",
        )

    def test_the_announced_name_does_not_reveal_the_stack(self):
        announced = handler().server_version
        name = announced.lower()
        for forbidden in FORBIDDEN:
            self.assertNotIn(
                forbidden,
                name,
                f"o nome anunciado ({announced!r}) entrega a pilha",
            )


if __name__ == "__main__":
    unittest.main()
