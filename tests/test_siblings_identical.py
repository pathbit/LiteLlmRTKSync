"""The common modules are the SAME text in the three siblings, byte for byte.

9RTKSync, OmniRTKSync and LiteLlmRTKSync are the same application. What changes
between them is color, name, logo, visual identity and whom each one connects to
-- and that lives entirely in `identity.py` (what is identity) and in
`gateway.py` (what is the gateway's domain). Everything else has to be the same
file, or "they are almost clones" becomes a promise nobody can check.

There are TWO measures here, and they do not use the same ruler -- it is worth
knowing which is which before reading a number:

- `IDENTICAL_MODULES` compares byte for byte, without NORMALIZING anything: zero
  substitution. That is only possible because (a) every intra-package import is
  relative in all three, so the package name does not appear in the text of the
  modules, and (b) after the canon, color, product name and gateway name exist
  only in `identity.py`, which is not on the list. A test that normalizes is a
  test that accepts divergence: with each extra `re.sub`, an agent gains a
  loophole. If it is ever necessary to normalize something, the right answer is
  to move that into `identity.py`;
- `DIVERGENCE_CEILINGS` is the ratchet of the modules that are STILL converging,
  and that one does normalize identity before measuring -- otherwise the number
  would be dominated by what changes on purpose.

That is why zeroing the ratchet does not promote a module by itself: a literal
`9Router` that the normalization hid may be left over. The module only enters
`IDENTICAL_MODULES` when the normalized divergence reaches zero AND the identity
terms have disappeared from the raw text.

In an isolated clone, without the siblings next to it, the test skips instead of
failing -- nobody should need the three repositories to run the suite of one.

The list grows with each module that converges. It is short on purpose: only what
is ALREADY identical goes in here, so that the test stays green from the first
day and any regression shows up immediately, not at the end of a migration.
"""

import difflib
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent

# Directory name of each sibling next to this repository.
SIBLINGS = ("9RTKSync", "OmniRTKSync", "LiteLlmRTKSync")

# Modules that have to be the same text in all three, relative to `src/<package>/`.
IDENTICAL_MODULES = (
    "auth.py",
    "credential_check.py",
    "boundary.py",
    "i18n.py",
    "legacy.py",
    "logs.py",
    "pagination.py",
    "prefs.py",
    "protection.py",
    "resources.py",
    "session.py",
    "oidc_transport.py",
    "sso.py",
)

# Modules that STILL diverge, with the ceiling measured on 2026-09-13. The
# convergence is work for several rounds, and a list that only accepted zero would
# leave the guard red for weeks -- permanent red is noise, and noise is ignored.
#
# So this is a ratchet: each number can only go DOWN. A round that increases the
# divergence fails on the spot, even if the whole suite is green, because that is
# how the three drifted apart in the first place -- nobody noticed.
#
# When a module reaches zero, it leaves here and goes into IDENTICAL_MODULES. That
# is the end of the line: the list below empty and the one above with everything.
#
# The measure normalizes what MUST change (name of the package, of the product,
# container prefix and name of the gateway) before comparing; what is left is
# real divergence.
#
# And the measure is taken in CANONICAL ORDER: the pair is always compared in the
# direction given by SIBLINGS, never "me against them". This is not fussiness --
# difflib indexes the second sequence and returns a different number when the
# order is swapped (the same sso.py gave 1354 from one side and 1388 from the
# other). Without a fixed order, the 9RTKSync suite passed and the
# LiteLlmRTKSync one failed with identical files, and the ceiling would become a
# ruler that stretches according to who measures.
#
# Measured on 2026-09-13, on the pair that diverges most for each module. No
# slack on purpose: a ceiling with a margin is permission to get a little worse,
# and "a little" is how a thousand lines of difference were reached.
# The ceiling of `web.py` went up from 759 to 765 on a single occasion, and the
# reason is recorded here because the ratchet exists precisely to demand it: six
# lines went into LiteLlmRTKSync to fix a screen that LIED. With the gateway
# down, `list_models()` raised, the `except` returned an empty list and the
# dashboard said "the gateway answered with an empty catalog" -- the operator
# went looking for a missing registration instead of looking at the gateway.
#
# In the siblings the catalog status is born in `gateway.py` and reaches `web.py`
# ready, in two lines; in LiteLlmRTKSync the read happens in `web.py` itself, so
# it takes four. The complete convergence of this point is to move the read into
# `gateway.py`, and that is still open.
# `web.py` went down from 578 to 574 on 2026-12-25: the `gateway` import in
# OmniRTKSync took the one-line-per-statement format of the siblings.
DIVERGENCE_CEILINGS = {
    "models.py": 7,
    "render.py": 560,
    "web.py": 573,
}

# What each product changes on purpose, and does not count as divergence.
IDENTITY_REPLACEMENTS = (
    ("nine_rtksync", "omni_rtksync", "litellm_rtksync"),
    ("9RTKSync", "OmniRTKSync", "LiteLlmRTKSync"),
    ("9rtk", "omnirtk", "litellmrtk"),
    ("9Router", "OmniRoute", "LiteLLM"),
)

# Line limit of the diff shown on failure: enough to see what changed without
# dumping a whole file into the terminal.
DIFF_LINES = 40


def canonical_order(name: str) -> int:
    """Position of the repository in SIBLINGS; a renamed clone goes to the end.

    It serves to fix the direction of the comparison. The comparison ignores case
    because on this machine the same repository is reached as `9RTKSync` and as
    `9rtksync` -- the editable installer recorded the path in lowercase, and the file
    system does not tell them apart. Without `.lower()`, whoever ran the suite from
    the lowercase path fell to the end of the order, measured every pair reversed and
    saw numbers that match no ceiling.
    """
    target = name.lower()
    for i, sibling in enumerate(SIBLINGS):
        if sibling.lower() == target:
            return i
    return len(SIBLINGS)


def package_of(root: pathlib.Path):
    """The package directory inside a repository, found through `identity.py`."""
    origin = root / "src"
    if not origin.is_dir():
        return None
    for candidate in sorted(origin.iterdir()):
        if (candidate / "identity.py").is_file():
            return candidate
    return None


class CommonModulesAreTheSameText(unittest.TestCase):
    def test_each_common_module_is_identical_to_the_siblings(self):
        my_package = package_of(ROOT)
        self.assertIsNotNone(my_package, "this repository has no src/<package>/identity.py")

        for sibling in SIBLINGS:
            sibling_root = ROOT.parent / sibling
            if sibling_root.resolve() == ROOT:
                continue
            if not sibling_root.is_dir():
                with self.subTest(sibling=sibling):
                    self.skipTest(f"sibling {sibling} is not next to this one; isolated clone")
                continue
            sibling_package = package_of(sibling_root)
            if sibling_package is None:
                with self.subTest(sibling=sibling):
                    self.skipTest(f"sibling {sibling} does not declare identity.py yet")
                continue

            for file_path in IDENTICAL_MODULES:
                with self.subTest(sibling=sibling, file_path=file_path):
                    mine = my_package / file_path
                    theirs = sibling_package / file_path
                    self.assertTrue(mine.is_file(), f"{file_path} does not exist in this repository")
                    self.assertTrue(
                        theirs.is_file(),
                        f"{file_path} does not exist in {sibling} -- that is how symmetry "
                        "disappears without anyone seeing",
                    )
                    my_text = mine.read_text(encoding="utf-8")
                    their_text = theirs.read_text(encoding="utf-8")
                    if my_text == their_text:
                        continue
                    difference = list(
                        difflib.unified_diff(
                            my_text.splitlines(keepends=True),
                            their_text.splitlines(keepends=True),
                            fromfile=f"{ROOT.name}/{file_path}",
                            tofile=f"{sibling}/{file_path}",
                        )
                    )
                    excerpt = "".join(difference[:DIFF_LINES])
                    if len(difference) > DIFF_LINES:
                        excerpt += f"... (+{len(difference) - DIFF_LINES} lines)\n"
                    self.fail(
                        f"{file_path} differs from {sibling}. If the difference is identity, "
                        f"it belongs in identity.py:\n{excerpt}"
                    )

    def test_divergence_of_converging_modules_does_not_grow(self):
        """Ratchet: what still differs can only differ less each round.

        Without this, convergence depends on someone remembering to measure. It was the
        lack of this measure that let `sso.py` diverge by a thousand lines between
        siblings that came out of the same design -- each agent wrote it their own way
        and nobody compared.
        """
        my_package = package_of(ROOT)
        self.assertIsNotNone(my_package)

        def normalize(path):
            text = path.read_text(encoding="utf-8", errors="ignore")
            for group in IDENTITY_REPLACEMENTS:
                for term in group:
                    text = text.replace(term, "X")
            return text.splitlines()

        exceeded = []
        for sibling in SIBLINGS:
            sibling_root = ROOT.parent / sibling
            if sibling_root.resolve() == ROOT or not sibling_root.is_dir():
                continue
            sibling_package = package_of(sibling_root)
            if sibling_package is None:
                continue

            for file_path, cap in sorted(DIVERGENCE_CEILINGS.items()):
                mine, theirs = my_package / file_path, sibling_package / file_path
                if not (mine.is_file() and theirs.is_file()):
                    continue
                # Canonical order: whoever comes first in SIBLINGS is always the left side,
                # be it "me" or "them". That way the three repositories measure the same pair
                # and arrive at the same number.
                if canonical_order(sibling) < canonical_order(ROOT.name):
                    left, right = theirs, mine
                else:
                    left, right = mine, theirs
                lines = sum(
                    1
                    for line in difflib.unified_diff(
                        normalize(left), normalize(right), n=0
                    )
                    if line[:1] in "+-" and line[:3] not in ("+++", "---")
                )
                if lines > cap:
                    exceeded.append(
                        f"{file_path} against {sibling}: {lines} lines, ceiling {cap} "
                        "-- the divergence INCREASED"
                    )

        self.assertEqual(
            exceeded,
            [],
            "convergence went backwards:\n  " + "\n  ".join(exceeded)
            + "\n\nIf the divergence grew on purpose, the ceiling is what needs "
            "a justification -- not the other way around.",
        )


if __name__ == "__main__":
    unittest.main()
