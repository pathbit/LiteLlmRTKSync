"""Identity of this product — the only file that may diverge from the siblings.

The three synchronizers of the RTKSync family are clones in code. What changes
between them is color, name, logo, port and whom each one connects to, and all
of that lives here. Past this file, no other module of the package writes a hex
color or the product or gateway name by hand — `tests/
test_identity_isolation.py` fails if one does it again.

This module imports NOTHING from the package, on purpose: that way any module
can import it without risk of an import cycle.

The set of UPPERCASE names here is a closed contract: `tests/
test_visual_identity.py` compares the set, and one extra name is a part that
only this dashboard knows how to draw.
"""

# Commercial name of the product, as it appears in the header and the tab title.
PRODUCT_NAME = "LiteLlmRTKSync"

# Gateway this synchronizer connects to, written as its brand.
GATEWAY_NAME = "LiteLLM"

# The same gateway as an identifier (lowercase, no space): it is what goes into
# a data field, provider label and configuration key.
GATEWAY_PROVIDER = "litellm"

# Prefix of this stack's containers in compose.
CONTAINER_PREFIX = "litellmrtk-"

# Default ports. The environment still rules (config.py reads the variable);
# only the factory value stays here, so there are no two sources of truth.
DASHBOARD_PORT = 8083
METRICS_PORT = 9093

# Brand icon from Bootstrap Icons, in the dashboard header.
PRODUCT_ICON = "bi-speedometer2"

# Drawing of the tab icon: the <path> element(s) inside the <g>. The frame
# (viewBox, rect, transform) is common to all three and lives in render.py.
FAVICON_GLYPH = (
    "<path d='M8 4a.5.5 0 0 1 .5.5V6a.5.5 0 0 1-1 0V4.5A.5.5 0 0 1 8 4M3.732 "
    "5.732a.5.5 0 0 1 .707 0l.915.914a.5.5 0 1 1-.708.708l-.914-.915a.5.5 0 0 "
    "1 0-.707M2 10a.5.5 0 0 1 .5-.5h1.586a.5.5 0 0 1 0 1H2.5A.5.5 0 0 1 2 "
    "10m9.5 0a.5.5 0 0 1 .5-.5h1.5a.5.5 0 0 1 0 1H12a.5.5 0 0 1-.5-.5m.754-4."
    "246a.39.39 0 0 0-.527-.02L7.547 9.31a.91.91 0 1 0 1.302 1.258l3.434-4."
    "297a.39.39 0 0 0-.029-.518z'/>"
    "<path fill-rule='evenodd' d='M0 10a8 8 0 1 1 15.547 2.661c-.442 1.253-1."
    "845 1.602-2.932 1.25C11.309 13.488 9.475 13 8 13c-1.474 0-3.31.488-4.615."
    "911-1.087.352-2.49.003-2.932-1.25A8 8 0 0 1 0 10m8-7a7 7 0 0 0-6.603 9."
    "329c.203.575.923.876 1.68.63C4.397 12.533 6.358 12 8 12s3.604.532 4.923."
    "96c.757.245 1.477-.056 1.68-.631A7 7 0 0 0 8 3'/>"
)

# Background of the tab icon. It is the theme's surface tone (`--surface`), not
# the base color: the base color in a 32px frame is too dark to tell one tab
# from another. It is percent-encoded because the SVG travels inside a URL.
FAVICON_COLOR = "%237d1414"

# Palette: the nine color roles of the theme. They exist in all three
# dashboards, with different values in each — this is what the visual identity
# consists of. What is NOT here (--text and the --bs-* overrides) is the same in
# all three and so lives in render.py.
PALETTE = {
    "--bg": "#6D0808",
    "--surface": "#7d1414",
    "--surface-2": "#8c1c1c",
    "--line": "#a32626",
    "--accent": "#ffce6b",
    "--accent-2": "#ffe0a3",
    "--brand-a": "#c62d2d",
    "--brand-b": "#ffce6b",
    "--text-dim": "#e3b9b9",
}

# Short identifier of the product, used in file, logger and cookie names.
# Derived from the commercial name so there is no second spelling.
_SLUG = PRODUCT_NAME.lower()

# Dashboard session cookie and SSO state cookie. Distinct names because they
# are distinct credentials: each one has its own signing domain.
SESSION_COOKIE_NAME = f"{_SLUG}_session"
STATE_COOKIE_NAME = f"{_SLUG}_sso_state"

# The two translation keys that depend on what THIS gateway does. The catalog
# in `i18n.py` is the same text in all three siblings; these two could not be,
# because 9Router and OmniRoute refresh OAuth credentials and LiteLLM only
# inspects -- there is no OAuth to refresh there. Calling all three a "renewal
# scheduler" would leave one of them lying on the screen.
#
# They stay here, and not in the catalog, because this is the file where what
# changes from product to product lives. `i18n.py` lays these on top of the
# common ones.
PRODUCT_LABELS = {
    "en": {
        "cron.title": "Inspection scheduler",
        "cron.result_line": "{inspected} inspected · {findings} findings ({duration}ms)",
    },
    "pt": {
        "cron.title": "Agendador de inspeção",
        "cron.result_line": "{inspected} inspecionados · {findings} achados ({duration}ms)",
    },
    "es": {
        "cron.title": "Programador de inspección",
        "cron.result_line": "{inspected} inspeccionados · {findings} hallazgos ({duration}ms)",
    },
}
