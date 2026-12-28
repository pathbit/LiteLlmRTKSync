"""Every page served declares the tab icon.

`/favicon.ico` answers 401 behind Basic Auth, so the browser cannot fetch it:
without an embedded `<link rel="icon">`, the tab is left with the generic
square. The dashboard is a tab the operator keeps open all day, and three
generic tabs side by side cannot be told apart.

The icon goes as a data URI for exactly that reason — it depends on no request,
and so it also works on the error page, which is served before any
authentication.
"""

import importlib
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
# The package is the only directory under src/ that declares an identity: finding
# it instead of writing the name keeps this test equal in the three repositories.
PACKAGE_DIR = next(
    p for p in sorted((ROOT / "src").iterdir()) if (p / "identity.py").is_file()
)
RENDER = PACKAGE_DIR / "render.py"


class EveryPageHasAnIcon(unittest.TestCase):
    def setUp(self):
        self.source = RENDER.read_text(encoding="utf-8")

    def test_the_icon_is_a_single_constant(self):
        """Duplicating the SVG on each page is how the two copies drift apart.

        The frame (viewBox, rect, transform) is common to the three dashboards and lives
        here; the drawing and the color come from identity.py. That is why the constant
        is built by concatenation instead of being written in one go.
        """
        # re.M because assertRegex uses re.search without flags, and a bare `^` would
        # only match at the first character of the file.
        self.assertIsNotNone(
            re.search(r'^FAVICON = \(\n\s+"data:image/svg\+xml,', self.source, re.M),
            "the icon has to be a constant at the top of the module",
        )

    def test_every_served_document_declares_the_icon(self):
        """Counts the <head> tags and requires a <link rel=icon> for each one."""
        heads = self.source.count("<head>")
        icons = len(re.findall(r'<link rel="icon" href="\{FAVICON\}">', self.source))
        self.assertEqual(
            icons,
            heads,
            f"{heads} documents served and {icons} icon declarations: "
            "the tab of one of them is left with the generic icon",
        )

    def test_the_icon_needs_no_request(self):
        """An href to a file would be fetched, and /favicon.ico answers 401."""
        module = importlib.import_module(f"{PACKAGE_DIR.name}.render")
        self.assertTrue(
            module.FAVICON.startswith("data:"),
            "the icon has to be a data URI: any URL would be fetched and get a 401",
        )


if __name__ == "__main__":
    unittest.main()
