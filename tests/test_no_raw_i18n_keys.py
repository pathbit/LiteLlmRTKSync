"""No translation key may reach the screen raw.

`translate()` returns the key itself when it does not find the text. The effect
is silent: nothing breaks, no test fails, and the operator reads `egress.title`
instead of "Network egress" — that is exactly what happened here, five times on
the same dashboard, until someone opened the screen and noticed.

The guard covers the keys written literally. The ones built at run time
(`translate(f"health.{status}")`) are left out on purpose: scanning them by
regex would report as orphans the nine `health.*` keys that exist and are used,
and a guard that lies loses the authority to fail.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCE_DIR = ROOT / "src" / "litellm_rtksync"
CATALOG = SOURCE_DIR / "i18n.py"

LOCALES = SOURCE_DIR / "locales"

# translate("literal.key", ...) — only the first argument, and only when it is a
# string literal. f-strings and variables do not match, which is what we want.
LITERAL_USE = re.compile(r'translate\(\s*"([a-z0-9_]+(?:\.[a-z0-9_]+)+)"')
DECLARATION = re.compile(r'^\s*"([a-z0-9_]+(?:\.[a-z0-9_]+)+)"\s*:', re.M)


def declared_keys():
    if LOCALES.is_dir():
        en_json = LOCALES / "en.json"
        if en_json.is_file():
            return set(DECLARATION.findall(en_json.read_text(encoding="utf-8")))
    return set(DECLARATION.findall(CATALOG.read_text(encoding="utf-8")))


def used_keys():
    used = {}
    for file_path in sorted(SOURCE_DIR.rglob("*.py")):
        if file_path.name == "i18n.py":
            continue
        text = file_path.read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), 1):
            for key in LITERAL_USE.findall(line):
                used.setdefault(key, f"{file_path.relative_to(ROOT)}:{number}")
    return used


class NoRawKeyOnScreen(unittest.TestCase):
    def test_every_used_key_exists_in_the_catalog(self):
        declared_vars = declared_keys()
        orphans = {k: location for k, location in used_keys().items() if k not in declared_vars}
        self.assertEqual(
            orphans,
            {},
            "these keys would reach the screen raw:\n  "
            + "\n  ".join(f"{k}  (used in {location})" for k, location in sorted(orphans.items())),
        )

    def test_the_three_languages_declare_the_same_set(self):
        """Missing in one language is the same defect, visible only to those who use that language."""
        if LOCALES.is_dir():
            sets = []
            for lang in ("en", "pt", "es"):
                catalog_file = LOCALES / f"{lang}.json"
                self.assertTrue(catalog_file.is_file(), f"catalog {lang}.json is missing")
                sets.append(set(DECLARATION.findall(catalog_file.read_text(encoding="utf-8"))))
        else:
            text = CATALOG.read_text(encoding="utf-8")
            # Each language block starts on a line such as `"en": {`
            blocks = re.split(r'^\s*"(?:en|pt|es)"\s*:\s*\{', text, flags=re.M)[1:]
            self.assertEqual(len(blocks), 3, "expected three language blocks in the catalog")
            sets = [set(DECLARATION.findall(b)) for b in blocks]
        for i, other in enumerate(sets[1:], start=1):
            missing_vars = sets[0] - other
            extra_vars = other - sets[0]
            self.assertEqual(missing_vars, set(), f"block {i} does not declare: {sorted(missing_vars)}")
            self.assertEqual(extra_vars, set(), f"block {i} declares extra: {sorted(extra_vars)}")


if __name__ == "__main__":
    unittest.main()
