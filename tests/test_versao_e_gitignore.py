"""Duas arrumações pequenas que só um teste mantém arrumadas.

- A versão que o pacote declara é a do `pyproject.toml`. Duas fontes escritas à
  mão divergem na primeira release em que alguém lembra de uma só.
- O `.gitignore` ignora toda variante de `.env` (`.env.local`,
  `.env.production`...) e mantém versionado só o `.env.example`. Uma variante
  local carrega a master key do proxy tanto quanto o `.env`.
"""

import importlib
import importlib.metadata
import pathlib
import re
import unittest
from unittest.mock import patch

import litellm_rtksync

RAIZ = pathlib.Path(__file__).resolve().parent.parent


def versao_do_pyproject() -> str:
    texto = (RAIZ / "pyproject.toml").read_text(encoding="utf-8")
    projeto = texto.split("[project]", 1)[1].split("\n[", 1)[0]
    achado = re.search(r'(?m)^version\s*=\s*"([^"]+)"', projeto)
    assert achado, "pyproject.toml sem [project].version"
    return achado.group(1)


def ignorado(caminho: str, padroes) -> bool:
    """Regra do git para um nome na raiz: vale o ÚLTIMO padrão que casa."""
    resultado = False
    for padrao in padroes:
        negado = padrao.startswith("!")
        if pathlib.PurePosixPath(caminho).match(padrao.lstrip("!")):
            resultado = not negado
    return resultado


class TestVersaoDoPacote(unittest.TestCase):
    def test_the_package_states_the_version_of_pyproject(self):
        self.assertEqual(litellm_rtksync.__version__, versao_do_pyproject())

    def test_it_is_the_version_of_the_installed_package(self):
        self.addCleanup(importlib.reload, litellm_rtksync)
        with patch("importlib.metadata.version", return_value="9.9.9") as perguntou:
            self.assertEqual(importlib.reload(litellm_rtksync).__version__, "9.9.9")
        perguntou.assert_called_once_with("LiteLlmRTKSync")

    def test_a_source_tree_that_was_never_installed_reads_pyproject(self):
        self.addCleanup(importlib.reload, litellm_rtksync)
        with patch("importlib.metadata.version", side_effect=importlib.metadata.PackageNotFoundError("LiteLlmRTKSync")):
            self.assertEqual(importlib.reload(litellm_rtksync).__version__, versao_do_pyproject())


class TestGitignoreDoEnv(unittest.TestCase):
    def setUp(self):
        linhas = (RAIZ / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.padroes = [
            linha.strip() for linha in linhas
            if linha.strip().lstrip("!").startswith(".env") and not linha.startswith("#")
        ]

    def test_every_local_variant_of_env_is_ignored(self):
        for nome in (".env", ".env.local", ".env.production", ".env.bak"):
            with self.subTest(nome=nome):
                self.assertTrue(ignorado(nome, self.padroes), self.padroes)

    def test_the_example_stays_versioned(self):
        self.assertFalse(ignorado(".env.example", self.padroes), self.padroes)
        self.assertTrue((RAIZ / ".env.example").is_file())


if __name__ == "__main__":
    unittest.main()
