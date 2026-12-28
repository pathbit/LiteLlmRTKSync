"""Visual identity contract: same shell in the three dashboards, own palette.

The product rule is just one -- "the frontends must have the same components, but
the colors change". That only holds up if the difference between the dashboards
is entirely in the VALUES of a closed set of tokens, and never in their
existence: one extra token in a dashboard is a component only it knows how to
draw, and the symmetry ends there.

Since the canon, the values no longer live in `render.py`: they live in
`identity.py`, the only file of the package that may diverge from the siblings.
This test started reading from there, and that is why it is itself IDENTICAL in
the three repositories — if the contract were different in any of them, this file
would need to be different, and `tests/test_siblings_identical.py` would fail.

This guard exists because the alternative is someone opening the three screens
side by side and noticing. That worked until it stopped working.
"""

import importlib
import importlib.util
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent

# The package is the only directory under src/ that declares an identity. Finding
# it instead of writing the name is what lets this file be the same in all three.
PACKAGE_DIR = next(
    p for p in sorted((ROOT / "src").iterdir()) if (p / "identity.py").is_file()
)
RENDER = PACKAGE_DIR / "render.py"

# Closed identity contract: exactly these names, not one more. An extra name here
# is a product decision that only one of the three made.
IDENTITY_CONTRACT = frozenset(
    {
        "PRODUCT_NAME",
        "GATEWAY_NAME",
        "GATEWAY_PROVIDER",
        "CONTAINER_PREFIX",
        "DASHBOARD_PORT",
        "METRICS_PORT",
        "PRODUCT_ICON",
        "FAVICON_GLYPH",
        "FAVICON_COLOR",
        "PALETTE",
        "SESSION_COOKIE_NAME",
        "STATE_COOKIE_NAME",
        # The few translation keys that depend on what this gateway does: 9Router and
        # OmniRoute refresh OAuth credentials, LiteLLM only inspects. They stay here so
        # that the catalog of i18n.py can be the SAME TEXT in all three -- and it is: the
        # three files have the same md5.
        "PRODUCT_LABELS",
    }
)

# ROLE tokens: they exist in all three, with different values in each one.
CHROMATIC_ROLES = {
    "--bg", "--surface", "--surface-2", "--line",
    "--accent", "--accent-2", "--brand-a", "--brand-b", "--text-dim",
}

# `--text` is structural, but the theme emits it along with the palette: it is
# checked in the DRAWN CSS, not in the code of render.py.
CANONICAL_TEXT_COLOR = "#e6e8ee"

# STRUCTURAL tokens: they exist in all three with the SAME value. They are what
# makes Bootstrap obey the palette instead of bringing its own, and that is why
# they remain written in render.py -- they are nobody's identity.
STRUCTURAL = {
    "--bs-btn-bg": "var(--accent)",
    "--bs-btn-border-color": "var(--accent)",
    "--bs-btn-color": "var(--bg)",
    "--bs-btn-hover-bg": "var(--accent-2)",
    "--bs-btn-hover-border-color": "var(--accent-2)",
    "--bs-btn-hover-color": "var(--bg)",
    "--bs-btn-active-bg": "var(--accent-2)",
    "--bs-btn-active-border-color": "var(--accent-2)",
    "--bs-btn-active-color": "var(--bg)",
    "--bs-table-bg": "transparent",
    "--bs-table-border-color": "var(--line)",
}


def identity_module():
    """Loads identity.py by path, without depending on the package name."""
    target = PACKAGE_DIR / "identity.py"
    spec = importlib.util.spec_from_file_location("identity_under_test", target)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tokens_of(text):
    """Extracts `--token: value;` from a stretch of CSS or code."""
    return {
        m.group(1): m.group(2).strip()
        for m in re.finditer(r"(--[a-z0-9-]+)\s*:\s*([^;{}]+);", text)
    }


def tokens_written_in_render():
    """Tokens still declared with a literal value inside render.py."""
    return tokens_of(RENDER.read_text(encoding="utf-8"))


def rendered_theme():
    """The `:root` block as the dashboard really serves it."""
    module = importlib.import_module(f"{PACKAGE_DIR.name}.render")
    return tokens_of(module.theme_tokens())


class IdentityContract(unittest.TestCase):
    def test_declares_exactly_the_contract_names(self):
        """Neither fewer (a piece without identity), nor more (a decision of only one)."""
        declared_names = {
            name
            for name in vars(identity_module())
            if name.isupper() and not name.startswith("_")
        }
        self.assertEqual(
            declared_names,
            set(IDENTITY_CONTRACT),
            "missing: "
            f"{sorted(set(IDENTITY_CONTRACT) - declared_names)}; extra: "
            f"{sorted(declared_names - set(IDENTITY_CONTRACT))}",
        )

    def test_palette_has_exactly_the_chromatic_roles(self):
        """Nine roles, in all three. One more is a component only this one draws."""
        palette = set(identity_module().PALETTE)
        self.assertEqual(
            palette,
            CHROMATIC_ROLES,
            f"contract tokens missing: {sorted(CHROMATIC_ROLES - palette)}; "
            f"tokens outside the contract: {sorted(palette - CHROMATIC_ROLES)} -- if the "
            "piece is legitimate, add the token to the contract of all THREE dashboards",
        )

    def test_each_chromatic_role_is_a_literal_color(self):
        """A `var(...)` here would be a role that depends on another one to exist."""
        for token, value in identity_module().PALETTE.items():
            self.assertRegex(
                value,
                r"^#[0-9a-fA-F]{6}$",
                f"{token} needs to be a hexadecimal color, not {value!r}",
            )


class TokenContract(unittest.TestCase):
    def test_render_declares_only_structural_tokens(self):
        """A chromatic role in render.py is identity leaking back into the common code."""
        declared_names = tokens_written_in_render()
        leaked = set(declared_names) & CHROMATIC_ROLES
        self.assertEqual(
            leaked,
            set(),
            f"chromatic roles written in render.py: {sorted(leaked)} -- "
            "their value belongs in identity.py",
        )
        missing_vars = set(STRUCTURAL) - set(declared_names)
        self.assertEqual(missing_vars, set(), f"structural tokens missing: {sorted(missing_vars)}")

    def test_rendered_theme_is_the_palette_plus_text(self):
        """The `:root` served to the browser has the nine roles and the text color."""
        expected_value = dict(identity_module().PALETTE)
        expected_value["--text"] = CANONICAL_TEXT_COLOR
        self.assertEqual(rendered_theme(), expected_value)

    def test_structural_tokens_have_canonical_values(self):
        """What is not color has to be identical in all three, or the component changes shape."""
        declared_names = tokens_written_in_render()
        for token, expected_value in STRUCTURAL.items():
            self.assertEqual(
                declared_names.get(token),
                expected_value,
                f"{token} is structural: the three dashboards declare {expected_value!r}",
            )


class PaletteConsistency(unittest.TestCase):
    def test_each_chromatic_role_has_its_own_color(self):
        """Two roles with the same color is a role that stopped existing.

        If the border and the brand have the same value, they became the same thing on
        the screen: the separation between surfaces disappears, or the brand stops
        standing out. The token is still there, but it plays no role at all.
        """
        palette = identity_module().PALETTE

        # Deliberate mirroring, the same in the three dashboards: the brand gradient ends
        # exactly on the accent color, so `--brand-b` repeats `--accent` by design
        # decision, not by carelessness. It is declared here so that the guard covers the
        # rest without giving a false positive on it.
        INTENTIONAL_MIRRORS = {frozenset({"--accent", "--brand-b"})}

        by_color = {}
        for token, value in palette.items():
            by_color.setdefault(value.lower(), []).append(token)
        collisions = {
            color: sorted(ts)
            for color, ts in by_color.items()
            if len(ts) > 1 and frozenset(ts) not in INTENTIONAL_MIRRORS
        }
        self.assertEqual(collisions, {}, "different roles with the same color: " + repr(collisions))

    def test_depth_ladder_rises(self):
        """bg darker than surface, surface than surface-2, and the line above them all."""
        palette = identity_module().PALETTE

        def luminance(token):
            v = palette[token].lstrip("#")
            r, g, b = (int(v[i : i + 2], 16) for i in (0, 2, 4))
            return 0.2126 * r + 0.7152 * g + 0.0722 * b

        ladder = ["--bg", "--surface", "--surface-2", "--line"]
        values = [luminance(t) for t in ladder]
        self.assertEqual(
            values,
            sorted(values),
            "the depth ladder has to go up: "
            + ", ".join(f"{t}={v:.0f}" for t, v in zip(ladder, values)),
        )

    def test_favicon_uses_the_surface_tone(self):
        """The icon frame is `--surface`: the base color is too dark at 32px."""
        ident = identity_module()
        self.assertEqual(
            ident.FAVICON_COLOR.lower(),
            ident.PALETTE["--surface"].replace("#", "%23").lower(),
            "the favicon background is the surface tone of the theme, percent-encoded",
        )


if __name__ == "__main__":
    unittest.main()
