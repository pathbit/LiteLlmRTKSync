"""Two small tidy-ups that only a test keeps tidy.

- The version the package declares is the one in `pyproject.toml`. Two sources
  written by hand diverge at the first release where someone remembers only one.
- `.gitignore` ignores every variant of `.env` (`.env.local`,
  `.env.production`...) and keeps only `.env.example` versioned. A local variant
  carries the proxy master key just as much as `.env`.
"""

import importlib
import importlib.metadata
import pathlib
import re
import unittest
from unittest.mock import patch

import litellm_rtksync

ROOT = pathlib.Path(__file__).resolve().parent.parent


def pyproject_version() -> str:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    project = text.split("[project]", 1)[1].split("\n[", 1)[0]
    found = re.search(r'(?m)^version\s*=\s*"([^"]+)"', project)
    assert found, "pyproject.toml without [project].version"
    return found.group(1)


def ignored(path: str, patterns) -> bool:
    """Git rule for a name at the root: the LAST matching pattern wins."""
    result = False
    for default in patterns:
        denied = default.startswith("!")
        if pathlib.PurePosixPath(path).match(default.lstrip("!")):
            result = not denied
    return result


class TestPackageVersion(unittest.TestCase):
    def test_the_package_states_the_version_of_pyproject(self):
        self.assertEqual(litellm_rtksync.__version__, pyproject_version())

    def test_it_is_the_version_of_the_installed_package(self):
        self.addCleanup(importlib.reload, litellm_rtksync)
        with patch("importlib.metadata.version", return_value="9.9.9") as asked:
            self.assertEqual(importlib.reload(litellm_rtksync).__version__, "9.9.9")
        asked.assert_called_once_with("LiteLlmRTKSync")

    def test_a_source_tree_that_was_never_installed_reads_pyproject(self):
        self.addCleanup(importlib.reload, litellm_rtksync)
        with patch("importlib.metadata.version", side_effect=importlib.metadata.PackageNotFoundError("LiteLlmRTKSync")):
            self.assertEqual(importlib.reload(litellm_rtksync).__version__, pyproject_version())


class TestEnvGitignore(unittest.TestCase):
    def setUp(self):
        lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.patterns = [
            line.strip() for line in lines
            if line.strip().lstrip("!").startswith(".env") and not line.startswith("#")
        ]

    def test_every_local_variant_of_env_is_ignored(self):
        for name in (".env", ".env.local", ".env.production", ".env.bak"):
            with self.subTest(name=name):
                self.assertTrue(ignored(name, self.patterns), self.patterns)

    def test_the_example_stays_versioned(self):
        self.assertFalse(ignored(".env.example", self.patterns), self.patterns)
        self.assertTrue((ROOT / ".env.example").is_file())


if __name__ == "__main__":
    unittest.main()
