"""Identity lives in ONE file, and this test is what makes that sentence true.

The three synchronizers are the same application with a different color, name,
logo and gateway. That only holds up if what differs is all in one place: as long
as "9Router" shows up in twenty-three files, any convergence is a promise, not a
verifiable fact.

This test runs ALONE -- it does not need the siblings next to it. It is what
keeps the divergence from coming back underneath `test_siblings_identical.py`: a
color reintroduced in `render.py` would break the comparison in the three
repositories at once, and the easiest way out would be to reintroduce it in all
three. Here the reintroduction fails on its own, in the repository that did it.

The list of exempt files is empty on purpose. If an exception is ever needed, it
becomes a named constant up here, with the reason written next to it -- so that
it shows up in the diff of whoever created it.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
# The package is the only directory under src/ that declares an identity: finding
# it instead of writing the name keeps this test equal in the three repositories.
PACKAGE_DIR = next(
    p for p in sorted((ROOT / "src").iterdir()) if (p / "identity.py").is_file()
)

# The only file allowed to write identity literally.
BOUNDARY_MODULE = "identity.py"

# No file is exempt. An empty list is a statement, not an oversight.
EXEMPT: tuple = ()

# The only color that may be written outside `identity.py`, and the reason: it is
# STRUCTURAL, not identity. The three dashboards declare exactly this value for
# `--text`, and `test_visual_identity.py` enforces that. If it changed in only
# one dashboard, that test would be the one to fail, not this one. It is named
# here so that it shows up in the diff of whoever one day wants a second
# exception.
STRUCTURAL_COLORS = {"#e6e8ee"}

FORBIDDEN_NAMES = [
    (re.compile(r"#[0-9a-fA-F]{6}\b"), "cor fora de identity.py"),
    (re.compile(r"9RTKSync|OmniRT[Kk]Sync|LiteLlmRTKSync"), "nome de produto literal"),
    (re.compile(r"9Router|OmniRoute|LiteLLM"), "nome de gateway literal"),
    (re.compile(r"9rtk-|omnirtk-|litellmrtk-"), "prefixo de container literal"),
    (
        re.compile(r"bi-lightning-charge-fill|bi-signpost-split-fill|bi-speedometer2"),
        "ícone do produto literal",
    ),
]


def package_files():
    for path in sorted(PACKAGE_DIR.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        relative = path.relative_to(PACKAGE_DIR).as_posix()
        if relative == BOUNDARY_MODULE or relative in EXEMPT:
            continue
        yield relative, path


class IdentityStaysInItsFile(unittest.TestCase):
    def test_no_module_hardcodes_identity(self):
        finding_count = []
        for relative, path in package_files():
            for number, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), 1
            ):
                without_structural = line
                for color in STRUCTURAL_COLORS:
                    without_structural = without_structural.replace(color, "")
                for default, reason in FORBIDDEN_NAMES:
                    if default.search(without_structural):
                        finding_count.append(f"{relative}:{number}  {reason}  ->  {line.strip()[:110]}")
        self.assertEqual(
            finding_count,
            [],
            "identidade fora de identity.py (importe de lá em vez de escrever):\n"
            + "\n".join(finding_count),
        )

    def test_the_boundary_exists_and_imports_nothing_from_the_package(self):
        """No internal import, or the file everyone imports becomes a cycle."""
        source = (PACKAGE_DIR / BOUNDARY_MODULE).read_text(encoding="utf-8")
        internal_imports = [
            line
            for line in source.splitlines()
            if re.match(r"\s*(from\s+\.|import\s+\.)", line)
        ]
        self.assertEqual(internal_imports, [], f"identity.py não pode importar do pacote: {internal_imports}")


if __name__ == "__main__":
    unittest.main()
