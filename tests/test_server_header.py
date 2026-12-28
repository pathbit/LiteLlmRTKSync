"""The Server header cannot announce the stack that serves the dashboard.

`BaseHTTPRequestHandler` answers, by default, `Server: BaseHTTP/0.6
Python/3.14.7` — the exact version of the interpreter, on the first line of EVERY
response, including the 401 that goes out before any authentication. It traveled
right above the CSP, the `X-Frame-Options: DENY` and the `nosniff` that the rest
of the header installs: the same response that closes the doors said which lock
it is.

An exact version is what a scanner needs to pick the right exploit, and nothing
in the product depends on publishing it.
"""

import importlib
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
# The package is the only directory under src/ that declares an identity: finding
# it instead of writing the name keeps this test equal in the three repositories.
PACKAGE_DIR = next(
    p for p in sorted((ROOT / "src").iterdir()) if (p / "identity.py").is_file()
)
HANDLER = PACKAGE_DIR / "web.py"

FORBIDDEN = ("python", "basehttp", "simplehttp", "wsgi")


def handler():
    """The class that actually answers, not the text of the module.

    Since the canon, `server_version` is the name coming from `identity.py`, not a
    literal: a test that looked for the literal would fail exactly the change that
    took the product name out of the common module.
    """
    return importlib.import_module(f"{PACKAGE_DIR.name}.web").DashboardHandler


class ServerHeaderLeaksNothing(unittest.TestCase):
    def test_the_handler_declares_its_own_name_and_an_empty_version(self):
        target = handler()
        self.assertTrue(
            target.server_version,
            "without server_version the BaseHTTP default announces the Python version",
        )
        self.assertEqual(
            target.sys_version,
            "",
            "sys_version has to be empty: it is what carries 'Python/3.x.y'",
        )

    def test_version_string_returns_only_the_name(self):
        """Without overriding it, the value goes out with a spare space at the end."""
        source = HANDLER.read_text(encoding="utf-8")
        self.assertIn(
            "def version_string",
            source,
            "BaseHTTPRequestHandler concatenates server_version + ' ' + sys_version",
        )

    def test_the_announced_name_does_not_reveal_the_stack(self):
        announced = handler().server_version
        name = announced.lower()
        for forbidden in FORBIDDEN:
            self.assertNotIn(
                forbidden,
                name,
                f"the announced name ({announced!r}) gives away the stack",
            )


if __name__ == "__main__":
    unittest.main()
