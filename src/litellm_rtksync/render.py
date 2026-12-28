"""Server-side rendering of the dashboard.

All the HTML is built here, on the server, with the data already embedded. The
browser never queries the gateway: it receives the finished page. That keeps the
credential entirely on the server side and makes the dashboard work even with
JavaScript disabled — jQuery is only there for comfort.

The shell is the same as in the sibling projects, on purpose: header, metric
cards, language selector, modals and footer are identical, and what changes are
the color tokens and the CONTENT of the domain tables.

The six cards exist in all three dashboards, always, and in this order: gateway
connection, scheduler, monitored connections, virtual keys, registered models
and resilience combos. When a gateway does not have the concept, the card
appears with the empty state explaining why — it never vanishes from the screen.
Asymmetry among the three is worse than an empty card: whoever opens the three
screens side by side needs to find the same parts in the same place.

Every grid paginates ten at a time, through `pagination.py`: a gateway catalog
reaches hundreds of models, and dumping them all at once makes the screen scroll
for minutes. The counter in the card header keeps showing the TOTAL — pagination
changes what is seen, not what exists.

Icons: Bootstrap Icons and flag-icons (icon fonts/CSS), never emoji.
Default language: English, with Portuguese and Spanish in the flag selector.
"""

import html
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .i18n import DEFAULT_LANGUAGE, LANGUAGES, normalize_language, translate
from .identity import (
    FAVICON_COLOR,
    FAVICON_GLYPH,
    PRODUCT_ICON,
    GATEWAY_NAME,
    PRODUCT_NAME,
    PALETTE,
)
from .pagination import PER_PAGE, slice_page, render_pagination
from .resources import (
    BOOTSTRAP_CSS,
    BOOTSTRAP_ICONS,
    BOOTSTRAP_JS,
    FLAG_ICONS,
    JQUERY_JS,
    LANGUAGE_SCRIPT,
    CHALLENGE_SCRIPT,
    DASHBOARD_SCRIPT,
    SSO_TEST_SCRIPT,
    cdn_stylesheet,
    cdn_script,
    inline_script,
)

# Tab icon, embedded as a data URI: /favicon.ico answers 401 behind Basic Auth,
# so a served file would leave the tab with no icon until the operator
# authenticated -- and the error page would never have any icon.
FAVICON = (
    "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'>"
    f"<rect width='32' height='32' rx='7' fill='{FAVICON_COLOR}'/>"
    "<g transform='translate(6 6) scale(1.25)' fill='%23ffffff'>"
    f"{FAVICON_GLYPH}</g></svg>"
)

# Typography: Google Fonts, with a system stack as fallback if the CDN goes down.
GOOGLE_FONTS = (
    "https://fonts.googleapis.com/css2?"
    "family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap"
)
FONT_STACK = "'Inter', system-ui, -apple-system, 'Segoe UI', Roboto, sans-serif"
MONO_STACK = "'JetBrains Mono', ui-monospace, SFMono-Regular, Menlo, monospace"

# Color roles in the order `:root` declares them, and what each one paints.
# The VALUES come from identity.py; the ORDER and the explanation are common to
# all three dashboards — this is what a shared shell consists of.
THEME_ROLES = (
    ("--bg", "page background"),
    ("--surface", "card"),
    ("--surface-2", "card header, chip"),
    ("--line", "border"),
    ("--accent", "primary action"),
    ("--accent-2", "secondary action, highlight"),
    ("--brand-a", "brand, gradient start"),
    ("--brand-b", "brand, gradient end"),
    ("--text-dim", "secondary text"),
)

# Text color: NOT a color role — it is the same in all three dashboards, and so
# it stays here and not in the identity.
TEXT_COLOR = "#e6e8ee"

PRE_LOGIN_ROLES = (
    "--bg", "--surface", "--surface-2", "--line", "--accent", "--accent-2",
    "--brand-a", "--brand-b", "--text-dim"
)


def theme_tokens(indent: str = "      ") -> str:
    """Builds the `--token: value;` lines of the dashboard's `:root` block."""
    lines = [
        f"{indent}{token}:{' ' * max(1, 12 - len(token))}{PALETTE[token]};   /* {role} */"
        for token, role in THEME_ROLES
    ]
    lines.append(f"{indent}--text:      {TEXT_COLOR};")
    return "\n".join(lines)


def pre_login_tokens() -> str:
    """The slice of the theme that the pre-login pages use, in one line."""
    values = " ".join(f"{token}: {PALETTE[token]};" for token in PRE_LOGIN_ROLES)
    return f"{values} --text: {TEXT_COLOR};"


# Semantic state -> (badge class, icon). The label comes from `health.<state>`
# at draw time, and is never stored in this table: a label embedded here would
# be stuck in one language and never translated.
#
# The table is the UNION of the states of the three gateways. A state this
# gateway never emits costs nothing and keeps the presentation identical in all
# three; a table cut per product is how the same state came to be painted in
# different colors on screens that should be the same.
HEALTH_PRESENTATION = {
    "active": ("text-bg-success", "bi-check-circle-fill"),
    "valid": ("text-bg-success", "bi-check-circle-fill"),
    "expiring_soon": ("text-bg-warning", "bi-hourglass-split"),
    "expired": ("text-bg-danger", "bi-x-octagon-fill"),
    "rate_limited": ("text-bg-warning", "bi-pause-circle-fill"),
    "blocked": ("text-bg-secondary", "bi-slash-circle-fill"),
    "over_budget": ("text-bg-danger", "bi-cash-stack"),
    "no_expiration": ("text-bg-secondary", "bi-infinity"),
    "unknown_expiry": ("text-bg-warning", "bi-calendar-x"),
    "unknown": ("text-bg-secondary", "bi-question-circle-fill"),
    # States coming from live validation of the credential.
    "invalid": ("text-bg-danger", "bi-shield-exclamation"),
    "unreachable": ("text-bg-warning", "bi-plug"),
    "not_checked": ("text-bg-secondary", "bi-dash-circle"),
    "disabled": ("text-bg-secondary", "bi-power"),
}


def esc(value: Any) -> str:
    """Escapes any value for safe insertion into HTML."""
    return html.escape(str(value if value is not None else ""), quote=True)


def format_duration(seconds: Optional[int], lang: str = DEFAULT_LANGUAGE) -> str:
    """Formats a duration in seconds in a readable way."""
    if seconds is None:
        return translate("duration.unlimited", lang)
    if seconds <= 0:
        return translate("duration.expired", lang)
    if seconds < 60:
        return f"{seconds}s"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} min"
    hours = minutes // 60
    rest = minutes % 60
    if hours < 24:
        return f"{hours}h {rest:02d}min"
    days = hours // 24
    return f"{days}d {hours % 24}h"


def format_timestamp(value: Optional[str]) -> str:
    """Normalizes an ISO timestamp for display.

    Replaces ONLY the "T" that separates date from time, not every "T" in the
    string. The previous version did `.replace("T", " ")` on the whole text, which
    made it destructive when applied twice: the first pass produced
    "2026-09-13 19:08:48 UTC", and the second ate the "T" of "UTC" and wrote
    "19:08:48 U C" on the screen. A defect that only shows when someone formats an
    already formatted value -- and that easily happens without anyone noticing.
    """
    if not value:
        return "—"
    text = str(value)
    if text.endswith("Z"):
        text = text[:-1] + " UTC"
    # The ISO separator is the "T" at position 10 (YYYY-MM-DDTHH:MM:SS).
    if len(text) > 10 and text[10] == "T":
        text = text[:10] + " " + text[11:]
    return text


def format_short_timestamp(value: Optional[str], lang: str = DEFAULT_LANGUAGE) -> str:
    """Compact date for the table cell: month, day and time, no year or seconds.

    The full form ("2026-09-13 18:40:52 UTC") does not fit in the column and was cut
    in half, which left the information worse than useless. The whole timestamp
    stays in the detail modal, one click from the row.
    """
    if not value:
        return "—"
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return format_timestamp(value)
    return moment.strftime(translate("format.short_datetime", lang))


def language_script() -> str:
    """Inline script to sync localStorage, sessionStorage and cookies."""
    return f"\n  {inline_script(LANGUAGE_SCRIPT)}"


def pathbit_footer(lang: str = DEFAULT_LANGUAGE, with_language_selector: bool = False) -> str:
    """The house signature, the same in all three dashboards and on EVERY screen.

    Outside the translation catalog on purpose: it is a proper name and company
    signature, not interface text -- and the line itself already mixes the two
    languages, as in the model. The year comes from the clock: a hand-written year
    ages silently, and nobody reviews a footer.

    The heart is `bi-heart-fill`, not the emoji: this module's header fixes
    "Bootstrap Icons, never emoji", and emoji change their drawing with the system.
    """
    year = datetime.now().year
    if with_language_selector:
        lang = normalize_language(lang)
        buttons = []
        for code, (label, flag) in LANGUAGES.items():
            active = " active" if code == lang else ""
            buttons.append(
                f'<a href="?lang={esc(code)}" '
                f'class="btn btn-outline-secondary btn-sm{active}" '
                f'data-language="{esc(code)}" title="{esc(label)}">'
                f'<span class="fi {esc(flag)} me-1"></span>{esc(label)}</a>'
            )
        grade = "".join(buttons)
        return f"""
    <footer class="login-footer w-100 py-3 mt-auto" style="background: rgba(0, 0, 0, 0.45); border-top: 1px solid var(--line);">
      <div class="container-fluid px-4 d-flex flex-column flex-sm-row align-items-center justify-content-between gap-3">
        <div class="d-flex align-items-center gap-2 mb-0">
          <span class="text-secondary small me-1"><i class="bi bi-globe2 me-1" aria-hidden="true"></i>{esc(translate("language.label", lang))}:</span>
          <div class="btn-group btn-group-sm" role="group" aria-label="{esc(translate("language.label", lang))}">
            {grade}
          </div>
        </div>
        <div class="text-secondary small text-center text-sm-end">
          Made with <i class="bi bi-heart-fill" style="color: var(--bs-purple)" aria-hidden="true"></i>
          by Pathbit - All rights reserved (c) {year}
        </div>
      </div>
    </footer>"""
    return f"""
    <footer class="text-center text-secondary small py-3 w-100">
      Made with <i class="bi bi-heart-fill" style="color: var(--bs-purple)" aria-hidden="true"></i>
      by Pathbit - All rights reserved (c) {year}
    </footer>"""

def render_notice_page(title: str, body: str, link_label: str = "",
                       refresh_url: str = "", meta_refresh: str = "",
                       lang: str = DEFAULT_LANGUAGE) -> bytes:
    """Standalone page for responses outside the authenticated dashboard.

    It is what the browser shows when the user presses ESC on the Basic Auth dialog,
    so it cannot contain a credential or a credential hint.

    The refresh installs a `<meta http-equiv="refresh">`, and exists for the landing
    of federated access: the return from the provider CANNOT be a 302 to "/",
    because in a redirect chain started on another site the browser does not send
    the `SameSite=Strict` cookie on the next hop -- the operator would land on
    "/login" with a valid session in their pocket. A 200 with refresh breaks the
    chain, and the following navigation is first-party.

    `refresh_url` receives the DESTINATION; `meta_refresh`, the raw content of the
    `<meta>` -- the spelling one sibling's `web.py` still uses. Both coexist until
    `web.py` converges, and whoever passes both sees `refresh_url` win.

    `lang` is the language of `title`, `body` and `link_label`: it goes to the
    `<html lang>` attribute, which screen readers use to pick the voice.
    """
    link = (
        f'<p><a href="/">{esc(link_label)}</a></p>' if link_label else ""
    )
    content = f"0;url={refresh_url}" if refresh_url else meta_refresh
    refresh = (
        f'<meta http-equiv="refresh" content="{esc(content)}">' if content else ""
    )
    return f"""<!DOCTYPE html>
<html lang="{esc(normalize_language(lang))}" data-bs-theme="dark">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="robots" content="noindex, nofollow">
  {refresh}
  <link rel="icon" href="{FAVICON}">
  <title>{esc(title)}</title>
  {cdn_stylesheet(BOOTSTRAP_CSS)}
  {cdn_stylesheet(BOOTSTRAP_ICONS)}
  <style>body {{ background: {PALETTE['--bg']}; }}</style>
</head>
<body class="d-flex flex-column min-vh-100 justify-content-between">
  <div class="flex-grow-1 d-flex align-items-center justify-content-center p-3">
    <div class="card text-center shadow-sm" style="max-width:34rem;width:100%">
      <div class="card-body p-4">
        <i class="bi bi-shield-lock fs-1 text-secondary d-block mb-3" aria-hidden="true"></i>
        <h1 class="h5 mb-3">{esc(title)}</h1>
        <p class="text-secondary mb-3">{esc(body)}</p>
        {link}
      </div>
    </div>
  </div>
</body>
</html>""".encode("utf-8")


def render_landing_page(lang: str = DEFAULT_LANGUAGE) -> bytes:
    """Landing page for the identity provider return: "Signing in..." and on to "/".

    It is NOT a 302. A redirect chain started on another site does not carry the
    `SameSite=Strict` cookie on the next hop, and the operator would land on the
    sign-in screen with a valid session in their pocket -- the symptom would look
    like a wrong password. This page is a new navigation, and the cookie travels in
    it.

    The destination is ALWAYS "/": no parameter of the return becomes a destination,
    or federated sign-in would become an authenticated open redirect.
    """
    lang = normalize_language(lang)
    return f"""<!DOCTYPE html>
<html lang="{esc(lang)}" data-bs-theme="dark">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="robots" content="noindex, nofollow">
  <meta http-equiv="refresh" content="0;url=/">
  <link rel="icon" href="{FAVICON}">
  <title>{PRODUCT_NAME}</title>
  {cdn_stylesheet(BOOTSTRAP_CSS)}
  {cdn_stylesheet(BOOTSTRAP_ICONS)}
  <style>body {{ background: {PALETTE['--bg']}; color: {TEXT_COLOR}; }}</style>
</head>
<body class="d-flex flex-column min-vh-100 justify-content-between">
  <div class="flex-grow-1 d-flex align-items-center justify-content-center p-3">
    <div class="card text-center shadow-sm" style="max-width:30rem;width:100%">
      <div class="card-body p-4">
        <span class="spinner-border text-secondary mb-3" role="status" aria-hidden="true"></span>
        <h1 class="h5 mb-2">{esc(translate("sso.landing_title", lang))}</h1>
        <p class="text-secondary mb-3">{esc(translate("sso.landing_body", lang))}</p>
        <p class="mb-0"><a href="/">{esc(translate("auth.updated_link", lang))}</a></p>
      </div>
    </div>
  </div>
  {pathbit_footer()}
</body>
</html>""".encode("utf-8")


def render_login_page(
    lang: str = DEFAULT_LANGUAGE,
    error: str = "",
    challenge: str = "",
    difficulty: int = 4,
    sso_name: str = "",
    sso_unavailable: bool = False,
    sso: Any = None,
    message: str = "",
    *,
    oidc_label_name: str = "",
    saml_label_name: str = "",
    password_enabled: bool = True,
) -> bytes:
    """Sign-in form, with the same shell and the same palette as the dashboard.

    It exists because the Basic Auth dialog is a BROWSER window: it cannot be
    translated or styled, offers no sign-out and is not HTML -- any tool that drives
    a browser stops at the dialog, because there is nothing on the page to fill in.
    This page solves all four at once.
    """
    lang = normalize_language(lang)
    if sso_name and not isinstance(sso_name, str):
        sso, sso_name = sso_name, ""
    if sso is not None:
        password_enabled = sso.password_is_on()
        if sso.oidc_is_on():
            oidc_label_name = sso.oidc_name()
        if sso.saml_is_on():
            saml_label_name = sso.saml_name()
    elif sso_name and not oidc_label_name and not saml_label_name:
        oidc_label_name = sso_name

    info_html = (
        f'<div class="alert alert-info d-flex align-items-center gap-2 mb-3" role="alert">'
        f'<i class="bi bi-info-circle-fill" aria-hidden="true"></i>'
        f'<span>{esc(message)}</span></div>'
        if message
        else ""
    )
    notice = (
        f'<div class="alert alert-danger d-flex align-items-center gap-2 mb-3" role="alert">'
        f'<i class="bi bi-exclamation-octagon-fill" aria-hidden="true"></i>'
        f'<span>{esc(error)}</span></div>'
        if error
        else ""
    )
    challenge_html = ""
    if challenge:
        from . import protection

        details = protection.challenge_details(challenge)
        if details:
            target_name = translate(f"auth.item_{details['target']}", lang)
            instruction = translate("auth.challenge_prompt", lang, item=target_name)
            buttons = []
            for item in details["options"]:
                icon = protection.item_icon(item)
                label = translate(f"auth.item_{item}", lang)
                buttons.append(
                    f'<button type="button" class="btn btn-outline-secondary btn-sm d-flex flex-column '
                    f'align-items-center justify-content-center p-2 flex-grow-1 challenge-btn" '
                    f'data-val="{esc(item)}" title="{esc(label)}" aria-label="{esc(label)}" style="min-width:44px">'
                    f'<i class="bi {icon} fs-5 mb-1" aria-hidden="true"></i>'
                    f'<span class="small" style="font-size:0.75rem">{esc(label)}</span>'
                    f'</button>'
                )
            button_grid = "".join(buttons)
            challenge_html = f"""
        <div id="challenge-box" class="mb-3 p-3 rounded" style="background:var(--bg);border:1px solid var(--line);transition:border-color .2s">
          <label class="form-label small d-flex align-items-center gap-2 mb-2 text-warning fw-semibold">
            <i class="bi bi-shield-check" aria-hidden="true"></i>
            <span>{esc(instruction)}</span>
          </label>
          <input type="hidden" name="challenge" value="{esc(challenge)}">
          <input type="hidden" name="answer" id="answer" value="">
          <div class="d-flex gap-2 justify-content-between my-1" role="group" aria-label="{esc(translate("auth.challenge", lang))}">
            {button_grid}
          </div>
          <div id="challenge-feedback" class="small mt-2 text-center text-info fw-semibold" style="display:none"></div>
          <div id="challenge-error" class="small mt-2 text-danger fw-semibold" style="display:none">
            <i class="bi bi-exclamation-octagon-fill me-1" aria-hidden="true"></i>{esc(translate("auth.select_challenge", lang))}
          </div>
        </div>
        {inline_script(CHALLENGE_SCRIPT)}"""
        else:
            challenge_html = (
                f'<input type="hidden" name="challenge" value="{esc(challenge)}">'
                f'<input type="hidden" name="answer" id="answer" value="">'
            )

    sso_buttons = []
    if oidc_label_name and saml_label_name and oidc_label_name == saml_label_name:
        oidc_label = f"{oidc_label_name} (OIDC)"
        saml_label = f"{saml_label_name} (SAML 2.0)"
    else:
        oidc_label = f"{oidc_label_name} (OIDC)" if oidc_label_name and "oidc" not in oidc_label_name.lower() else oidc_label_name
        saml_label = f"{saml_label_name} (SAML 2.0)" if saml_label_name and "saml" not in saml_label_name.lower() else saml_label_name

    if oidc_label:
        sso_buttons.append(
            f'<a class="btn btn-outline-light w-100 d-inline-flex align-items-center '
            f'justify-content-center gap-2 mb-2" href="/sso/oidc/start" rel="nofollow">'
            f'<i class="bi bi-shield-check text-info" aria-hidden="true"></i>'
            f'{esc(translate("sso.sign_in_with", lang, provider=oidc_label))}</a>'
        )
    if saml_label:
        sso_buttons.append(
            f'<a class="btn btn-outline-light w-100 d-inline-flex align-items-center '
            f'justify-content-center gap-2 mb-2" href="/sso/saml/start" rel="nofollow">'
            f'<i class="bi bi-shield-lock text-warning" aria-hidden="true"></i>'
            f'{esc(translate("sso.sign_in_with", lang, provider=saml_label))}</a>'
        )
    elif sso_unavailable and not sso_buttons:
        sso_buttons.append(
            '<p class="text-secondary small mt-3 mb-0 d-flex align-items-start gap-2">'
            '<i class="bi bi-plug" aria-hidden="true"></i>'
            f'<span>{esc(translate("sso.unavailable", lang))}</span></p>'
        )

    if password_enabled:
        form_html = f"""<form method="post" action="/login">
          <div class="mb-3">
            <label class="form-label small" for="username">{esc(translate("auth.user", lang))}</label>
            <input class="form-control" id="username" name="username" autocomplete="username" autofocus required>
          </div>
          <div class="mb-4">
            <label class="form-label small" for="password">{esc(translate("auth.password", lang))}</label>
            <input class="form-control" id="password" name="password" type="password"
                   autocomplete="current-password" required>
          </div>
          {challenge_html}
          <button class="btn btn-primary w-100 fw-semibold" type="submit">
            <i class="bi bi-box-arrow-in-right me-1" aria-hidden="true"></i>{esc(translate("auth.enter", lang))}
          </button>
        </form>"""
        if sso_buttons:
            sso_block = (
                f'<div class="d-flex align-items-center gap-2 my-3 text-secondary small">'
                f'<hr class="flex-grow-1 my-0"><span>{esc(translate("sso.or", lang))}</span>'
                f'<hr class="flex-grow-1 my-0"></div>'
                + "".join(sso_buttons)
            )
        else:
            sso_block = ""
    else:
        form_html = ""
        sso_block = "".join(sso_buttons)

    return f"""<!DOCTYPE html>
<html lang="{esc(lang)}" data-bs-theme="dark">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="robots" content="noindex, nofollow">
  <link rel="icon" href="{FAVICON}">
  <title>{PRODUCT_NAME}</title>
  {cdn_stylesheet(BOOTSTRAP_CSS)}
  {cdn_stylesheet(BOOTSTRAP_ICONS)}
  {cdn_stylesheet(FLAG_ICONS)}
  {language_script()}
  <style>
    :root {{ {pre_login_tokens()} }}
    body {{ background: var(--bg); color: var(--text); font-family: {FONT_STACK}; }}
    .card {{ background: var(--surface); border: 1px solid var(--line); border-radius: .5rem; }}
    .brand-mark {{ width: 2.25rem; height: 2.25rem; display: grid; place-items: center; border-radius: .5rem;
                   background: color-mix(in srgb, var(--brand-b) 22%, transparent);
                   border: 1px solid color-mix(in srgb, var(--brand-b) 45%, transparent);
                   color: #fff; font-size: 1.15rem; }}
    .btn-primary {{ --bs-btn-bg: var(--accent); --bs-btn-border-color: var(--accent);
                    --bs-btn-color: var(--bg); --bs-btn-hover-bg: var(--accent-2);
                    --bs-btn-hover-border-color: var(--accent-2); --bs-btn-hover-color: var(--bg);
                    --bs-btn-active-bg: var(--accent-2); --bs-btn-active-border-color: var(--accent-2);
                    --bs-btn-active-color: var(--bg); }}
    .form-control {{ background: var(--bg); border-color: var(--line); color: var(--text); }}
    .form-control:focus {{ background: var(--bg); color: var(--text);
                           border-color: var(--accent); box-shadow: 0 0 0 .2rem color-mix(in srgb, var(--accent) 25%, transparent); }}
    .action-bar {{ display: flex; align-items: center; gap: .5rem; }}
    .action-bar .btn {{ height: 2rem; padding: 0 .65rem; display: inline-flex; align-items: center; }}
    .dropdown-menu {{ background: var(--surface); border: 1px solid var(--line); }}
    .dropdown-item {{ color: var(--text); }}
    .dropdown-item:hover, .dropdown-item:focus {{ background: var(--surface-2); color: var(--text); }}
    .dropdown-item.active {{ background: var(--accent); color: var(--bg); }}
  </style>
</head>
<body class="d-flex flex-column min-vh-100 justify-content-between">
  <header class="d-flex align-items-center justify-content-between px-3 px-sm-4 py-3 border-bottom" style="border-color: var(--line) !important;">
    <div class="d-flex align-items-center gap-3">
      <span class="brand-mark"><i class="bi {PRODUCT_ICON}" aria-hidden="true"></i></span>
      <div>
        <h1 class="h5 mb-0 fw-bold">{PRODUCT_NAME}</h1>
        <span class="text-secondary small font-monospace">{GATEWAY_NAME}</span>
      </div>
    </div>
    <div class="action-bar">
      {render_language_switcher(lang)}
    </div>
  </header>
  <div class="flex-grow-1 d-flex align-items-center justify-content-center p-3">
    <main class="card shadow-sm" style="max-width:26rem;width:100%">
      <div class="card-body p-4">
        <div class="d-flex align-items-center gap-3 mb-3">
          <span class="brand-mark"><i class="bi bi-key-fill" aria-hidden="true"></i></span>
          <div>
            <h2 class="h5 mb-0 fw-bold">{esc(translate("auth.login_title", lang))}</h2>
            <span class="text-secondary small">{esc(translate("auth.login_intro", lang))}</span>
          </div>
        </div>
        {info_html}
        {notice}
        {form_html}
        {sso_block}
      </div>
    </main>
  </div>
  {pathbit_footer(lang, with_language_selector=False)}
  {cdn_script(BOOTSTRAP_JS)}
</body>
</html>""".encode("utf-8")


def health_badge(status: str, lang: str) -> str:
    """Builds the health badge with a font icon."""
    css, icon = HEALTH_PRESENTATION.get(status, HEALTH_PRESENTATION["unknown"])
    label = translate(f"health.{status}", lang)
    return (
        f'<span class="badge {css} d-inline-flex align-items-center gap-1">'
        f'<i class="bi {icon}" aria-hidden="true"></i>{esc(label)}</span>'
    )


def render_language_switcher(current: str) -> str:
    """Language selector with real flags (flag-icons), not emoji."""
    current = normalize_language(current)
    _, current_flag = LANGUAGES[current]
    items = []
    for code, (label, flag) in LANGUAGES.items():
        active = " active" if code == current else ""
        items.append(
            f'<li><a class="dropdown-item d-flex align-items-center gap-2{active}" '
            f'href="?lang={esc(code)}" data-language="{esc(code)}">'
            f'<span class="fi {esc(flag)}"></span>{esc(label)}</a></li>'
        )
    return f"""
        <div class="dropdown m-0">
          <button class="btn btn-outline-light btn-sm dropdown-toggle d-inline-flex align-items-center gap-2"
                  type="button" data-bs-toggle="dropdown" aria-expanded="false"
                  aria-label="{esc(translate('language.label', current))}">
            <span class="fi {esc(current_flag)}"></span>
          </button>
          <ul class="dropdown-menu dropdown-menu-end">{"".join(items)}
          </ul>
        </div>"""


def metric_card(label: str, value: Any, icon: str, tone: str) -> str:
    return f"""
      <div class="col-6 col-lg-3">
        <div class="card metric h-100">
          <div class="card-body">
            <div class="d-flex align-items-center gap-2 metric-label">
              <i class="bi {icon} {tone}" aria-hidden="true"></i><span>{esc(label)}</span>
            </div>
            <div class="metric-value {tone}">{esc("—" if value is None else value)}</div>
          </div>
        </div>
      </div>"""


def render_security_banner(is_default_password: bool, lang: str) -> str:
    if not is_default_password:
        return ""
    return f"""
      <div class="alert alert-warning d-flex align-items-center justify-content-between gap-3" role="alert">
        <div class="d-flex align-items-start gap-2">
          <i class="bi bi-shield-exclamation fs-5" aria-hidden="true"></i>
          <div><strong>{esc(translate("security.title", lang))}</strong>
            {translate("security.body", lang)}</div>
        </div>
        <button class="btn btn-warning btn-sm text-nowrap" data-bs-toggle="modal" data-bs-target="#credentialsModal">
          <i class="bi bi-key-fill me-1" aria-hidden="true"></i>{esc(translate("action.change_credentials", lang))}
        </button>
      </div>"""


def render_credentials_modal(auth_from_env: bool, lang: str, asks_current_password: bool = True) -> str:
    """Body of the credential change modal.

    No value comes prefilled: a username suggested on screen is half of the
    credential handed for free to whoever opens the page. `asks_current_password` is
    false only in a session opened with the recovery credential.
    """
    if auth_from_env:
        return f"""
          <div class="alert alert-secondary d-flex align-items-center gap-2 mb-0" role="note">
            <i class="bi bi-lock-fill" aria-hidden="true"></i>
            <div>{translate("auth.env_managed", lang)}</div>
          </div>"""
    current_password_field = (
        f"""
            <div class="mb-3">
              <label class="form-label" for="currentPassword">{esc(translate("sso.current_password", lang))}</label>
              <input type="password" class="form-control" id="currentPassword" name="current_password"
                     autocomplete="current-password" required>
            </div>"""
        if asks_current_password
        else ""
    )
    return f"""
          <form method="post" action="/actions/credentials">
            <div class="mb-3">
              <label class="form-label" for="newUser">{esc(translate("auth.user", lang))}</label>
              <input class="form-control" id="newUser" name="user" autocomplete="username" required>
            </div>{current_password_field}
            <div class="mb-3">
              <label class="form-label" for="newPassword">{esc(translate("auth.new_password", lang))}</label>
              <input type="password" class="form-control" id="newPassword" name="password"
                     minlength="8" maxlength="20" autocomplete="new-password" required
                     pattern="(?=.*[a-z])(?=.*[A-Z])(?=.*\\d)(?=.*[^A-Za-z0-9]).{{8,20}}"
                     title="{esc(translate("password.policy", lang))}">
              <div class="form-text">{esc(translate("password.policy", lang))}</div>
            </div>
            <button class="btn btn-primary w-100" type="submit">
              <i class="bi bi-save me-1" aria-hidden="true"></i>{esc(translate("action.save_credentials", lang))}
            </button>
          </form>"""


def render_flash(flash: Optional[Dict[str, str]]) -> str:
    if not flash:
        return ""
    tone = flash.get("tone", "info")
    icon = {
        "success": "bi-check-circle-fill",
        "danger": "bi-exclamation-octagon-fill",
        "warning": "bi-exclamation-triangle-fill",
        "info": "bi-info-circle-fill",
    }.get(tone, "bi-info-circle-fill")
    return f"""
      <div class="alert alert-{esc(tone)} d-flex align-items-center gap-2" role="status" data-notice>
        <i class="bi {icon}" aria-hidden="true"></i>
        <div>{esc(flash.get("message", ""))}</div>
      </div>"""


def empty_state(message: str, hint: str = "") -> str:
    """The family's empty-state block: bi-inbox icon, one sentence and the hint.

    The four table cards use exactly this block. Each of them exists in all three
    dashboards by contract; when this product's gateway does not have that concept,
    or has no data yet, the card stays on the screen and the sentence says why it is
    empty HERE. Asymmetry of cards is worse than an empty state.
    """
    extra_line = f'\n          <div class="small mt-2">{esc(hint)}</div>' if hint else ""
    return f"""
        <div class="text-center text-secondary py-5">
          <i class="bi bi-inbox fs-1 d-block mb-2" aria-hidden="true"></i>
          {esc(message)}{extra_line}
        </div>"""


def detail_button(modal_id: str, lang: str) -> str:
    """(i) button of the row, which opens the detail modal of that item."""
    return f"""<button class="btn btn-outline-light btn-sm py-0 px-2" type="button"
                        data-bs-toggle="modal" data-bs-target="#{esc(modal_id)}"
                        title="{esc(translate("table.details", lang))}">
                  <i class="bi bi-info-circle" aria-hidden="true"></i>
                </button>"""


def render_detail_modal(modal_id: str, title: str, lines: List[tuple], lang: str,
                        extra: str = "") -> str:
    """Detail modal in the family's format: title, pairs and one extra.

    The modal is returned as a loose block to be emitted AFTER the table: a `<div>`
    inside `<tbody>` is invalid HTML, and the browser moves it out on its own --
    which turns every table row into a layout surprise.
    """
    body = "".join(
        f'<dt class="col-5 text-secondary fw-normal">{esc(label)}</dt>'
        f'<dd class="col-7 text-end">{value}</dd>'
        for label, value in lines
    )
    return f"""
  <div class="modal fade" id="{esc(modal_id)}" tabindex="-1" aria-hidden="true">
    <div class="modal-dialog modal-dialog-centered">
      <div class="modal-content">
        <div class="modal-header">
          <h2 class="modal-title h6 d-inline-flex align-items-center gap-2">
            <i class="bi bi-info-circle" aria-hidden="true"></i>{esc(title)}
          </h2>
          <button type="button" class="btn-close" data-bs-dismiss="modal"
                  aria-label="{esc(translate("action.close", lang))}"></button>
        </div>
        <div class="modal-body">
          <dl class="row mb-0 small">{body}</dl>
          {extra}
        </div>
      </div>
    </div>
  </div>"""


def domain_table_header(rows: List[str], lang: str) -> str:
    """The shell of the domain tables: ALWAYS the same seven columns.

    Connections, virtual keys and models are different things read the same way --
    who serves it, what it is called, what type it is, how it is, how much time is
    left, when it was refreshed, and the (i) that opens the rest. A single shell
    keeps the column widths identical across the cards and the three dashboards.
    """
    return f"""
        <div class="table-responsive">
          <table class="table table-dark table-hover align-middle mb-0 domain-table">
            <colgroup>
              <col class="c-provider"><col class="c-name"><col class="c-type">
              <col class="c-status"><col class="c-expiry"><col class="c-renewal">
              <col class="c-detail">
            </colgroup>
            <thead>
              <tr>
                <th scope="col">{esc(translate("table.provider", lang))}</th>
                <th scope="col">{esc(translate("table.name", lang))}</th>
                <th scope="col">{esc(translate("table.type", lang))}</th>
                <th scope="col">{esc(translate("table.status", lang))}</th>
                <th scope="col">{esc(translate("table.remaining", lang))}</th>
                <th scope="col">{esc(translate("table.last_refresh", lang))}</th>
                <th scope="col" class="text-end">{esc(translate("table.details", lang))}</th>
              </tr>
            </thead>
            <tbody>{"".join(rows)}
            </tbody>
          </table>
        </div>"""


def paginated_grid(name: str, table_html: str, state: Dict[str, Any], query: Any,
                  lang: str, details: str = "") -> str:
    """Envelope of a grid: the table, the page bar and the row modals.

    Every grid of the dashboard goes through here, and it is what guarantees ten
    rows per page in all of them -- a grid that did not go through would be exactly
    the one dumping the whole catalog on the screen.

    The envelope `id` is the target of the bar link (`#grid-<name>`): without it,
    changing pages reloads the screen at the top and the operator loses sight of the
    table they were reading.

    The modals come out AFTER the envelope, never from inside the table: a `<div>`
    in `<tbody>` is invalid HTML, and the browser moves it out on its own.
    """
    return f"""
        <div id="grid-{esc(name)}">{table_html}{render_pagination(state, query, translate, lang)}
        </div>""" + details


def render_remaining_seconds(remaining: Optional[int], lang: str, unreadable: bool = False) -> str:
    """Remaining validity of an item that is not a connection (virtual key, model).

    With no declared deadline the key is static: valid until disabled, and that is
    a true "no expiry" -- not the missing data that render_remaining treats with
    caution in the OAuth case.
    """
    if remaining is not None:
        return esc(format_duration(remaining, lang))
    key = "health.unknown_expiry" if unreadable else "duration.no_expiry_short"
    return f'<span class="text-secondary">{esc(translate(key, lang))}</span>'


def render_timestamp_cell(timestamp: Optional[str], lang: str, icon: str) -> str:
    """Short timestamp cell, with the full value kept in the modal."""
    if not timestamp:
        return f'<span class="text-secondary">{esc(translate("table.never_refreshed", lang))}</span>'
    return (f'<i class="bi {icon} me-1 text-secondary" aria-hidden="true"></i>'
            f'<span class="font-monospace">{esc(format_short_timestamp(timestamp, lang))}</span>')


def render_remaining(remaining: Optional[int], lang: str) -> str:
    """Remaining validity, without calling unlimited what is merely missing.

    A virtual key with no readable `expires` has an **undeclared** expiry, not an
    eternal credential. Saying "unlimited" would assert something the data does not
    support, and it is precisely the assertion that makes the operator stop looking.
    """
    if remaining is None:
        return (
            '<span class="text-warning d-inline-flex align-items-center gap-1">'
            '<i class="bi bi-exclamation-triangle" aria-hidden="true"></i>'
            f'{esc(translate("duration.unknown_expiry", lang))}</span>'
        )
    return esc(format_duration(remaining, lang))


def render_optional_number(value: Any, lang: str) -> str:
    """A number that may not have been declared.

    Absence is **not declared**, never "unlimited": saying unlimited would assert a
    decision nobody made, and it is precisely the assertion that makes the operator
    stop looking.
    """
    if value in (None, ""):
        return f'<span class="text-secondary">{esc(translate("table.not_declared", lang))}</span>'
    return f'<span class="font-monospace">{esc(value)}</span>'


def team_chip(team_id: Optional[str], team_aliases: Optional[Dict[str, str]], lang: str) -> str:
    """Team cell: the alias when there is one, the id when there is not.

    The gateway's `/key/list` ALWAYS returns `team_alias` null — the alias only
    exists in `/team/list`. So the readable label arrives here from outside, in a
    `{team_id: team_alias}` map; without it the screen would show the raw UUID,
    which is correct but unreadable. The id stays in the `title` even when there is
    an alias: whoever needs to match the screen with the API still can.
    """
    if not team_id:
        return f'<span class="text-secondary">{esc(translate("table.not_declared", lang))}</span>'
    display_alias = (team_aliases or {}).get(team_id)
    if not display_alias or display_alias == team_id:
        return f'<span class="provider-chip" title="{esc(team_id)}">{esc(team_id)}</span>'
    return f'<span class="provider-chip" title="{esc(team_id)}">{esc(display_alias)}</span>'


def render_key_details(key: Any, modal_id: str, refresh_margin: int, lang: str,
                       team_aliases: Optional[Dict[str, str]] = None) -> str:
    """Modal with what does not fit in the virtual key row.

    Limits, budget cap, expiry instant and model list are diagnostic data: squeezed
    into the table, they pushed the useful columns off the screen. The token NEVER
    goes in here — the alias already arrives masked.
    """
    data = key.to_dict(refresh_margin)
    lines = [
        (translate("table.team", lang), team_chip(data.get("teamId"), team_aliases, lang)),
        (translate("table.status", lang), health_badge(data["healthStatus"], lang)),
        (translate("table.remaining", lang), render_remaining(data["remainingSeconds"], lang)),
        (translate("table.expires_at", lang),
         f'<span class="font-monospace">{esc(format_timestamp(data["expiresAt"]))}</span>'
         if data.get("expiresAt")
         else f'<span class="text-secondary">{esc(translate("table.not_declared", lang))}</span>'),
        (translate("table.rpm_limit", lang), render_optional_number(data.get("rpmLimit"), lang)),
        (translate("table.tpm_limit", lang), render_optional_number(data.get("tpmLimit"), lang)),
        (translate("table.max_budget", lang), render_optional_number(data.get("maxBudget"), lang)),
        (translate("table.spend", lang), f'<span class="font-monospace">{esc(f"{key.spend:.4f}")}</span>'),
    ]
    extra = ""
    models = data.get("models") or []
    if models:
        items = "".join(f'<li class="font-monospace small">{esc(m)}</li>' for m in models)
        extra = (f'<p class="text-secondary small mb-1 mt-3">{esc(translate("table.models", lang))}</p>'
                 f'<ul class="mb-0">{items}</ul>')
    return render_detail_modal(modal_id, data["alias"], lines, lang, extra)


def render_key_issued(key: Any, lang: str) -> str:
    """When the key was issued -- the only timestamp it has.

    A virtual key does not renew: it is born with a deadline and expires. The column
    exists to match the siblings', and what fits in it here is the issue date.
    """
    return render_timestamp_cell(getattr(key, "created_at", None), lang, "bi-clock")


def render_keys_table(keys: List[Any], refresh_margin: int, lang: str,
                      team_aliases: Optional[Dict[str, str]] = None,
                      query: Any = None) -> str:
    """Virtual keys issued by the gateway, one per row, in the seven columns."""
    if not keys:
        return empty_state(translate("keys.empty", lang))

    visible, state = slice_page(keys, "keys", query)
    rows = []
    details = []
    # Modal id by INDEX, never by alias: an alias accepts spaces, accents and
    # slashes, and none of that is valid as an HTML element id.
    for index, key in enumerate(visible):
        modal_id = f"key-detail-{index}"
        # The alias already arrives masked when the key has no name: the model builds
        # the identification, so that the mask holds in every output.
        rows.append(f"""
            <tr>
              <td>{team_chip(key.team_id, team_aliases, lang)}</td>
              <td class="fw-semibold font-monospace">{esc(key.alias)}</td>
              <td class="text-nowrap">
                <i class="bi bi-key me-1 text-secondary" aria-hidden="true"></i>{esc(translate("type.virtual_key", lang))}
              </td>
              <td>{health_badge(key.health_status(refresh_margin), lang)}</td>
              <td class="text-nowrap">{render_remaining(key.remaining_seconds, lang)}</td>
              <td class="text-nowrap small">{render_key_issued(key, lang)}</td>
              <td class="text-end">{detail_button(modal_id, lang)}</td>
            </tr>""")
        details.append(render_key_details(key, modal_id, refresh_margin, lang, team_aliases))

    return paginated_grid("keys", domain_table_header(rows, lang), state, query,
                         lang, "".join(details))


def credential_label(model: Any, lang: str) -> str:
    """WHERE the model credential comes from — never what it is.

    The key declared in the registry is a secret and appears nowhere on the page;
    what the operator needs to know is whether there is a credential and where it
    lives.

    About the last case, which is the most common and least obvious: the gateway's
    `/model/info` **removes** `api_key` from the response — `pop("api_key", None)`,
    before any masking. A model with a perfectly valid key arrives here with no
    field at all, and calling that "no declared credential" would assert something
    false about the registry: it sends the operator looking for a configuration
    that already exists. What happened was something else — the gateway did not
    expose the field — and that is what the screen says. `credential.env` and
    `credential.inline` remain here because they describe the registry correctly if
    one day the route returns it again; today, by this path, they are unreachable.
    """
    if model.key_is_env_reference:
        return translate("credential.env", lang)
    if model.uses_named_credential:
        return translate("credential.named", lang)
    if model.api_key:
        return translate("credential.inline", lang)
    return translate("credential.absent", lang)


def render_model_details(model: Any, modal_id: str, state: Optional[str], lang: str) -> str:
    """Modal with what does not fit in the model row.

    `api_base` is a whole address and the provider name is a long identifier with
    no spaces: in the cell, the two either overflow the column or force the whole
    table to scroll. The model KEY never appears — only where it comes from.
    """
    not_declared = f'<span class="text-secondary">{esc(translate("table.not_declared", lang))}</span>'
    lines = [
        (translate("table.provider", lang),
         f'<span class="provider-chip">{esc(model.provider)}</span>' if model.provider
         else not_declared),
        (translate("credential.title", lang), esc(credential_label(model, lang))),
        (translate("table.status", lang),
         health_badge(state, lang) if state
         else f'<span class="text-secondary">{esc(translate("health.not_checked", lang))}</span>'),
        (translate("table.api_base", lang),
         f'<span class="font-monospace">{esc(model.api_base)}</span>' if model.api_base
         else not_declared),
    ]
    return render_detail_modal(modal_id, model.name, lines, lang)


def render_models_table(models: List[Any], states: Dict[str, str], lang: str,
                        catalog_state: str = "ok", query: Any = None) -> str:
    """Registered models, in the same seven columns as the siblings.

    Two columns show a dash on purpose: a model registry entry in the gateway has
    no expiry or refresh -- what expires is the credential at the provider, and the
    gateway does not tell that. A dash with the explanation in the modal is honest;
    making up a date would not be.

    `catalog_state` carries WHY the list came back empty. Without it, "no model"
    and "it could not be asked" draw the same screen, and the operator goes looking
    for a missing registry entry when the problem was that the gateway had not
    responded.
    """
    if not models:
        reason = {
            "no_key": "models.no_key",
            "unreachable": "models.unreachable",
        }.get(catalog_state, "models.empty")
        return empty_state(translate(reason, lang))

    visible, state = slice_page(models, "models", query)
    rows = []
    details = []
    for index, model in enumerate(visible):
        modal_id = f"model-detail-{index}"
        provider = (f'<span class="provider-chip">{esc(model.provider)}</span>'
                    if model.provider else '<span class="text-secondary">—</span>')
        # With live validation off there is no state to show: a gray badge saying
        # "unknown" would be making up a verdict nobody issued.
        verdict = states.get(model.id or model.name)
        status_cell = (health_badge(verdict, lang) if verdict
                       else '<span class="text-secondary">—</span>')
        rows.append(f"""
            <tr>
              <td>{provider}</td>
              <td class="fw-semibold font-monospace">{esc(model.name)}</td>
              <td class="text-nowrap">
                <i class="bi bi-cpu me-1 text-secondary" aria-hidden="true"></i>{esc(credential_label(model, lang))}
              </td>
              <td>{status_cell}</td>
              <td class="text-secondary">—</td>
              <td class="text-secondary">—</td>
              <td class="text-end">{detail_button(modal_id, lang)}</td>
            </tr>""")
        details.append(render_model_details(model, modal_id, verdict, lang))

    return paginated_grid("models", domain_table_header(rows, lang), state, query,
                         lang, "".join(details))


# Severity of the model verdicts, from WORST to best. The connection aggregates
# the models it serves, and aggregating by average would hide exactly the case
# that matters: a destination with nine accepted models and one refused has a
# problem.
STATUS_SEVERITY = (
    "invalid",
    "unreachable",
    "rate_limited",
    "unsupported",
    "unknown",
    "not_checked",
    "valid",
)


def worst_state(states: List[str]) -> Optional[str]:
    """The worst verdict of a set, or None when nobody issued a verdict."""
    present = [e for e in states if e]
    if not present:
        return None
    for state in STATUS_SEVERITY:
        if state in present:
            return state
    # A state outside the known vocabulary cannot be promoted to "ok": the badge
    # already falls back to "unknown", and that is what the screen should say.
    return present[0]


def render_connection_details(connection: Any, state: Optional[str], lang: str,
                              modal_id: str) -> str:
    """Modal with what does not fit in the connection row.

    The destination address is a whole URL and the list of served models can have
    dozens of names: both overflow the column. The CREDENTIAL never appears by
    value — only the name the operator gave it in the gateway.
    """
    not_declared = f'<span class="text-secondary">{esc(translate("table.not_declared", lang))}</span>'
    lines = [
        (translate("table.provider", lang),
         f'<span class="provider-chip">{esc(connection.provider)}</span>' if connection.provider
         else not_declared),
        (translate("table.api_base", lang),
         f'<span class="font-monospace">{esc(connection.api_base)}</span>' if connection.api_base
         else not_declared),
        (translate("credential.title", lang),
         f'<span class="font-monospace">{esc(connection.credential_name)}</span>'
         if connection.credential_name
         else esc(credential_label(connection.models[0], lang)) if connection.models
         else not_declared),
        (translate("table.status", lang),
         health_badge(state, lang) if state
         else f'<span class="text-secondary">{esc(translate("health.not_checked", lang))}</span>'),
        (translate("table.remaining", lang),
         f'<span class="text-secondary">{esc(translate("connections.lifecycle_note", lang))}</span>'),
    ]
    extra = ""
    names = connection.model_names
    if names:
        items = "".join(f'<li class="font-monospace small">{esc(n)}</li>' for n in names)
        extra = (f'<p class="text-secondary small mb-1 mt-3">'
                 f'{esc(translate("connections.served_models", lang))}</p>'
                 f'<ul class="mb-0">{items}</ul>')
    return render_detail_modal(modal_id, connection.name, lines, lang, extra)


def render_connections_table(connections: List[Any], model_states: Dict[str, str],
                             lang: str, query: Any = None) -> str:
    """Monitored connections: the destinations behind the registered models.

    The same seven columns as the siblings. Two of them show a dash on purpose: a
    gateway destination has no expiry or refresh — what expires is the credential
    at the provider, and the gateway does not tell that. A dash with the
    explanation in the modal is honest; making up a date would not be.
    """
    if not connections:
        return empty_state(translate("connections.empty", lang),
                            translate("connections.empty_hint", lang))

    visible, state = slice_page(connections, "connections", query)
    rows = []
    details = []
    # Modal id by INDEX: the connection name is a URL or a free label,
    # and none of that is valid as an element id.
    for index, connection in enumerate(visible):
        modal_id = f"connection-detail-{index}"
        verdict = worst_state([model_states.get(m.id or m.name) for m in connection.models])
        status_cell = (health_badge(verdict, lang) if verdict
                       else '<span class="text-secondary">—</span>')
        provider = (f'<span class="provider-chip">{esc(connection.provider)}</span>'
                    if connection.provider else '<span class="text-secondary">—</span>')
        kind = (credential_label(connection.models[0], lang) if connection.models
                else translate("credential.absent", lang))
        rows.append(f"""
            <tr>
              <td>{provider}</td>
              <td class="fw-semibold">{esc(connection.name)}
                <div class="small text-secondary">{len(connection.models)} {esc(translate("table.models", lang))}</div>
              </td>
              <td class="text-nowrap">
                <i class="bi bi-hdd-network me-1 text-secondary" aria-hidden="true"></i>{esc(kind)}
              </td>
              <td>{status_cell}</td>
              <td class="text-secondary">—</td>
              <td class="text-secondary">—</td>
              <td class="text-end">{detail_button(modal_id, lang)}</td>
            </tr>""")
        details.append(render_connection_details(connection, verdict, lang, modal_id))

    return paginated_grid("connections", domain_table_header(rows, lang), state, query,
                         lang, "".join(details))


def render_combos_table(combos: List[Dict[str, Any]], lang: str, query: Any = None) -> str:
    """Resilience combos: the combo and the cascade it triggers.

    The fallback type becomes a chip next to the name when the gateway classifies
    it. Two combos with the same main model and different cascades, without saying
    why they fire, would be confusing; a gateway that does not classify does not
    send the key, and the row comes out without a chip.
    """
    if not combos:
        return empty_state(translate("combos.empty", lang),
                            translate("combos.empty_hint", lang))

    visible, state = slice_page(combos, "combos", query)
    rows = []
    for combo in visible:
        models = combo.get("models") or []
        if isinstance(models, str):
            models = [models]
        preview = ", ".join(str(m) for m in models[:4])
        if len(models) > 4:
            preview += f" (+{len(models) - 4})"
        kind_label_key = combo.get("kindLabelKey") or ""
        chip = (f' <span class="provider-chip">{esc(translate(kind_label_key, lang))}</span>'
                if kind_label_key else "")
        rows.append(f"""
            <tr>
              <td class="fw-semibold">{esc(combo.get("name", "—"))}{chip}</td>
              <td class="small text-secondary">{esc(preview) or "—"}</td>
            </tr>""")

    table_html = f"""
        <div class="table-responsive">
          <table class="table table-dark table-hover align-middle mb-0">
            <thead>
              <tr>
                <th scope="col">{esc(translate("table.combo", lang))}</th>
                <th scope="col">{esc(translate("table.cascade", lang))}</th>
              </tr>
            </thead>
            <tbody>{"".join(rows)}
            </tbody>
          </table>
        </div>"""
    return paginated_grid("combos", table_html, state, query, lang)


def render_cron_history(history: List[Dict[str, Any]], lang: str) -> str:
    """List of scheduler runs, each with the log of what happened.

    The counter alone does not tell "nothing to report" from "the inspection
    failed". The log of each cycle is what answers that question without forcing
    anyone to open the service log file.
    """
    if not history:
        return f'<p class="text-secondary small mb-0">{esc(translate("cron.no_runs", lang))}</p>'

    items = []
    for index, entry in enumerate(history):
        failed = not entry.get("success", True) or entry.get("error")
        tone = "danger" if failed else "secondary"
        icon = "bi-exclamation-octagon-fill" if failed else "bi-check-circle"
        log_lines = entry.get("log") or []
        if entry.get("error") and not any(str(entry["error"]) in line for line in log_lines):
            log_lines = [translate("engine.error_line", lang, detail=entry["error"]), *log_lines]

        body = (
            "<pre class=\"cron-log mb-0\">" + esc("\n".join(log_lines)) + "</pre>"
            if log_lines
            else f'<p class="text-secondary small mb-0">{esc(translate("cron.nothing_logged", lang))}</p>'
        )

        items.append(f"""
          <div class="accordion-item">
            <h3 class="accordion-header">
              <button class="accordion-button collapsed py-2" type="button"
                      data-bs-toggle="collapse" data-bs-target="#cycle{index}"
                      aria-expanded="false" aria-controls="cycle{index}">
                <span class="d-flex align-items-center gap-2 w-100 pe-3">
                  <i class="bi {icon} text-{tone}" aria-hidden="true"></i>
                  <span class="font-monospace small">{esc(format_timestamp(entry.get("timestamp")))}</span>
                  <span class="ms-auto small text-secondary">
                    {esc(cycle_line(entry, lang))}
                  </span>
                </span>
              </button>
            </h3>
            <div id="cycle{index}" class="accordion-collapse collapse">
              <div class="accordion-body py-2">{body}</div>
            </div>
          </div>""")

    # Each cycle carries the index of its page: the script shows one at a time
    # without touching the server. Ten per page, as in every grid of the dashboard.
    per_page = PER_PAGE
    total = len(items)
    last = max(1, (total + per_page - 1) // per_page)
    blocks = []
    for i, item in enumerate(items):
        blocks.append(f'<div class="history-cycle" data-page="{i // per_page + 1}">{item}</div>')

    if last == 1:
        return f'''<div class="accordion accordion-flush" id="cronHistory">{"".join(blocks)}</div>'''

    buttons = "".join(
        f'''<li class="page-item{" active" if n == 1 else ""}">
             <button class="page-link history-page" type="button" data-goto="{n}">{n}</button>
           </li>'''
        for n in range(1, last + 1)
    )
    return f'''<div class="accordion accordion-flush" id="cronHistory">{"".join(blocks)}</div>
      <nav class="d-flex justify-content-between align-items-center pt-3" aria-label="{esc(translate("pagination.label", lang))}">
        <span class="text-secondary small" id="historyCount"
              data-total="{total}" data-per-page="{per_page}"></span>
        <ul class="pagination pagination-sm mb-0">{buttons}</ul>
      </nav>'''


def cycle_line(result: Dict[str, Any], lang: str) -> str:
    """The summary of a cycle: how many were looked at and what the cycle produced.

    Both markers travel together because the scheduler's job changes with the
    gateway -- one refreshes credentials, another reports findings -- and the
    translated sentence uses the marker of its product. `str.format` ignores what
    is left over, so passing both keeps the SAME call correct in all three
    dashboards; choosing one would make the other's count show up as zero on the
    screen.
    """
    renewed_count = result.get("refreshedCount", result.get("findingsCount", 0))
    finding_count = result.get("findingsCount", result.get("refreshedCount", 0))
    return translate(
        "cron.result_line",
        lang,
        inspected=result.get("totalInspected", 0),
        refreshed=renewed_count,
        findings=finding_count,
        duration=result.get("durationMs", 0),
    )


def render_cron_card(cron: Dict[str, Any], lang: str) -> str:
    """Scheduler card: the cycle state and the result of the last pass."""
    active = bool(cron.get("active"))
    state_icon = "bi-broadcast text-success" if active else "bi-pause-circle text-secondary"
    state_text = (
        translate("cron.active", lang, interval=cron.get("intervalSeconds", "—"))
        if active
        else translate("cron.disabled", lang)
    )
    last = cron.get("lastResult") or {}
    failed = bool(last) and (not last.get("success", True) or last.get("error"))

    # The scheduler total counts one thing in each gateway: one adds up refreshed
    # credentials, the other adds up inspection findings. The state itself says
    # which, through the counter it keeps -- labeling by product would make the
    # screen promise a number that cycle never produces.
    if "totalFindings" in cron:
        total_label, cycle_total = "cron.total_findings", cron.get("totalFindings", 0)
    else:
        total_label, cycle_total = "cron.total_renewals", cron.get("totalRenewals", 0)

    return f"""
      <div class="card h-100">
        <div class="card-header d-flex align-items-center justify-content-between">
          <span class="d-inline-flex align-items-center gap-2">
            <i class="bi bi-alarm" aria-hidden="true"></i>{esc(translate("cron.title", lang))}
          </span>
          <div class="d-flex gap-2">
            <button class="btn btn-outline-light btn-sm" type="button"
                    data-bs-toggle="modal" data-bs-target="#historyModal">
              <i class="bi bi-list-columns-reverse me-1" aria-hidden="true"></i>Logs
              {'<span class="badge text-bg-danger ms-1">!</span>' if failed else ""}
            </button>
            <form method="post" action="/actions/cron" class="m-0">
              <button class="btn btn-outline-light btn-sm" type="submit">
                <i class="bi bi-play-fill me-1" aria-hidden="true"></i>{esc(translate("cron.run_now", lang))}
              </button>
            </form>
          </div>
        </div>
        <div class="card-body">
          <p class="d-flex align-items-center gap-2 mb-3">
            <i class="bi {state_icon}" aria-hidden="true"></i><span>{esc(state_text)}</span>
          </p>
          <dl class="row mb-0 small">
            <dt class="col-4 text-secondary fw-normal">{esc(translate("cron.next_run", lang))}</dt>
            <dd class="col-8 text-end font-monospace text-nowrap">{esc(format_timestamp(cron.get("nextRunAt")))}</dd>
            <dt class="col-4 text-secondary fw-normal">{esc(translate(total_label, lang))}</dt>
            <dd class="col-8 text-end font-monospace">{esc(cycle_total)}</dd>
            <dt class="col-4 text-secondary fw-normal mt-2">{esc(translate("cron.last_result", lang))}</dt>
            <dd class="col-8 text-end font-monospace small mb-0 mt-2 {'text-danger' if failed else ''}">
              {esc(cycle_line(last, lang) if last else translate("cron.no_runs", lang))}
              {esc(last.get("error") or "")}
            </dd>
          </dl>
        </div>
      </div>"""


def render_gateway_card(gateway: Dict[str, Any], db_path: str, lang: str) -> str:
    """Gateway liveness card.

    It exists so that "the dashboard is up" and "the gateway is up" are never
    confused: they are two separate processes, and the dashboard responds even with
    the gateway down.

    The database and diagnosis lines only appear when the state BRINGS the `dbOk`
    flag. A gateway that keeps no database of its own has nothing to say there, and
    drawing "database not found" for it would assert a failure that does not exist.
    """
    online = bool(gateway.get("online"))
    tone = "text-success" if online else "text-danger"
    icon = "bi-plug-fill" if online else "bi-plug"
    code = gateway.get("statusCode")
    label = (
        (f'ONLINE (HTTP {esc(code)})' if code else "ONLINE")
        if online
        else f'{esc(translate("gateway.offline", lang))} — '
             f'{esc(gateway.get("error") or translate("gateway.no_response", lang))}'
    )

    # Reads the flag; the textual summary never serves as a boolean.
    has_db_status = "dbOk" in gateway
    db_ok = bool(gateway.get("dbOk"))
    if online and db_ok:
        diagnosis = translate("gateway.diag_ok", lang)
    elif online:
        diagnosis = translate("gateway.diag_db_failed", lang)
    else:
        diagnosis = translate("gateway.diag_gateway_failed", lang)

    db_block = f"""
            <dt class="col-5 text-secondary fw-normal">{esc(translate("gateway.database", lang))}</dt>
            <dd class="col-7 text-end font-monospace text-truncate" title="{esc(db_path)}">
              {esc(translate("gateway.db_summary", lang,
                            connections=gateway.get("dbConnections", 0),
                            combos=gateway.get("dbCombos", 0))
                   if db_ok else translate("gateway.db_missing", lang))}
            </dd>
            <dt class="col-5 text-secondary fw-normal">{esc(translate("gateway.diagnostics", lang))}</dt>
            <dd class="col-7 text-end font-monospace mb-0 {tone}">{esc(diagnosis)}</dd>""" if has_db_status else ""

    return f"""
      <div class="card h-100">
        <div class="card-header d-flex align-items-center justify-content-between">
          <span class="d-inline-flex align-items-center gap-2">
            <i class="bi bi-hdd-network" aria-hidden="true"></i>{esc(translate("gateway.title", lang))}
          </span>
          <form method="post" action="/actions/test-gateway" class="m-0">
            <button class="btn btn-outline-light btn-sm" type="submit">
              <i class="bi bi-activity me-1" aria-hidden="true"></i>{esc(translate("action.test_connection", lang))}
            </button>
          </form>
        </div>
        <div class="card-body">
          <dl class="row mb-0 small">
            <dt class="col-5 text-secondary fw-normal">{esc(translate("gateway.gateway", lang))}</dt>
            <dd class="col-7 text-end font-monospace text-truncate">{esc(gateway.get("url") or "—")}</dd>
            <dt class="col-5 text-secondary fw-normal">{esc(translate("gateway.status", lang))}</dt>
            <dd class="col-7 text-end font-monospace {tone}">
              <i class="bi {icon} me-1" aria-hidden="true"></i>{label}
            </dd>
            <dt class="col-5 text-secondary fw-normal">{esc(translate("gateway.latency", lang))}</dt>
            <dd class="col-7 text-end font-monospace{'' if has_db_status else ' mb-0'}">{esc(gateway.get("latencyMs", "—"))} ms</dd>{db_block}
          </dl>
        </div>
      </div>"""


def _text_field(name: str, label: str, value: str, help_text: str = "",
                    placeholder: str = "", disabled_field: bool = False) -> str:
    """A text field of the SSO form, with translated label and help."""
    disabled_attr = " disabled" if disabled_field else ""
    hint = f'<div class="form-text">{esc(help_text)}</div>' if help_text else ""
    return f"""
              <div class="mb-3">
                <label class="form-label small" for="sso_{esc(name)}">{esc(label)}</label>
                <input class="form-control form-control-sm" id="sso_{esc(name)}" name="{esc(name)}"
                       value="{esc(value)}" placeholder="{esc(placeholder)}"
                       autocomplete="off" spellcheck="false"{disabled_attr}>
                {hint}
              </div>"""


_sso_field = _text_field


def render_sso_modal(
    sso_view: Any = None,
    lang: str = DEFAULT_LANGUAGE,
    *args,
    **kwargs,
) -> str:
    """Body of the SSO configuration modal: OIDC and SAML2 tabs, enable and test controls.

    The client secret is NEVER redisplayed. The screen only says that a stored
    value exists and offers a field to replace it; saving with the field blank
    keeps what is already there.
    """
    lang = normalize_language(lang)

    if hasattr(sso_view, "base_url"):
        sso_obj = sso_view
        prov = sso_obj.provider
        password_on = sso_obj.password_enabled
        oidc_on = sso_obj.oidc_enabled
        saml_on = sso_obj.saml_enabled
        base_url = sso_obj.base_url or ""
        issuer = sso_obj.issuer or ""
        client_id = sso_obj.client_id or ""
        scopes = sso_obj.scopes or ""
        allowed_domains = ", ".join(sso_obj.domains)
        allowed_emails = ", ".join(sso_obj.emails)
        idp_entity_id = sso_obj.idp_entity_id or ""
        idp_sso_url = sso_obj.idp_sso_url or ""
        idp_cert = sso_obj.idp_cert or ""
        has_secret = sso_obj.has_secret
        secret_from_env = sso_obj.secret_is_from_env
        disabled_by_env = sso_obj.disabled_in_env
        from .sso import saml_available
        saml_ok = saml_available()
        callback = sso_obj.callback_url() if base_url else ""
    elif isinstance(sso_view, dict) and "config" in sso_view:
        data = dict(sso_view)
        config = dict(data.get("config") or {})
        prov = config.get("enabled", "")
        password_on = config.get("password_enabled", "1") != "0"
        oidc_on = config.get("oidc_enabled", "1" if prov in ("oidc", "both", "all") else "0") == "1"
        saml_on = config.get("saml_enabled", "1" if prov in ("saml", "both", "all") else "0") == "1"
        base_url = config.get("base_url", "")
        issuer = config.get("issuer", "") or config.get("oidc_issuer", "")
        client_id = config.get("client_id", "") or config.get("oidc_client_id", "")
        scopes = config.get("scopes", "") or config.get("oidc_scopes", "")
        allowed_domains = config.get("allowed_domains", "")
        allowed_emails = config.get("allowed_emails", "")
        idp_entity_id = config.get("saml_idp_entity_id", "") or config.get("idp_entity_id", "")
        idp_sso_url = config.get("saml_idp_sso_url", "") or config.get("idp_sso_url", "")
        idp_cert = config.get("saml_idp_cert", "") or config.get("idp_cert", "")
        has_secret = bool(data.get("has_secret"))
        secret_from_env = bool(data.get("secret_from_env"))
        disabled_by_env = bool(data.get("disabled_by_env"))
        saml_ok = bool(data.get("saml_available"))
        callback = data.get("callback_url") or ""
    else:
        config = dict(sso_view or {})
        prov = config.get("enabled", "")
        password_on = config.get("password_enabled", "1") != "0"
        oidc_on = config.get("oidc_enabled", "1" if prov in ("oidc", "both", "all") else "0") == "1"
        saml_on = config.get("saml_enabled", "1" if prov in ("saml", "both", "all") else "0") == "1"
        base_url = config.get("base_url", "")
        issuer = config.get("issuer", "") or config.get("oidc_issuer", "")
        client_id = config.get("client_id", "") or config.get("oidc_client_id", "")
        scopes = config.get("scopes", "") or config.get("oidc_scopes", "")
        allowed_domains = config.get("allowed_domains", "")
        allowed_emails = config.get("allowed_emails", "")
        idp_entity_id = config.get("saml_idp_entity_id", "") or config.get("idp_entity_id", "")
        idp_sso_url = config.get("saml_idp_sso_url", "") or config.get("idp_sso_url", "")
        idp_cert = config.get("saml_idp_cert", "") or config.get("idp_cert", "")
        has_secret = bool(args[0]) if len(args) > 0 else bool(config.get("has_secret"))
        secret_from_env = bool(args[1]) if len(args) > 1 else bool(config.get("secret_from_env"))
        disabled_by_env = bool(args[2]) if len(args) > 2 else bool(config.get("disabled_by_env"))
        from .sso import saml_available
        saml_ok = bool(config.get("saml_available", saml_available()))
        callback = str(args[3]) if len(args) > 3 else (config.get("callback_url") or "")

    env_notice = (
        f"""
          <div class="alert alert-warning d-flex align-items-start gap-2" role="note">
            <i class="bi bi-exclamation-triangle-fill" aria-hidden="true"></i>
            <div>{esc(translate("sso.disabled_by_env", lang))}</div>
          </div>"""
        if disabled_by_env
        else ""
    )

    secret_state = (
        translate("sso.secret_from_env", lang)
        if secret_from_env
        else (
            translate("sso.secret_stored", lang)
            if has_secret
            else translate("sso.secret_missing", lang)
        )
    )

    callback_block = (
        f"""
              <div class="mb-3">
                <label class="form-label small">{esc(translate("sso.callback_url", lang))}</label>
                <div class="form-control form-control-sm font-monospace text-truncate"
                     title="{esc(callback)}">{esc(callback)}</div>
                <div class="form-text">{esc(translate("sso.callback_help", lang))}</div>
              </div>"""
        if callback
        else ""
    )

    test_labels = (
        f' data-testing="{esc(translate("sso.testing", lang))}"'
        f' data-failed="{esc(translate("sso.test_failed", lang))}"'
        f' data-bad-response="{esc(translate("sso.test_bad_response", lang))}"'
        f' data-network-error="{esc(translate("sso.test_network_error", lang))}"'
    )

    oidc_tab = f"""
              {callback_block}
              {_text_field("issuer", translate("sso.issuer", lang),
                               issuer, translate("sso.issuer_help", lang),
                               "https://accounts.google.com")}
              {_text_field("client_id", translate("sso.client_id", lang),
                               client_id)}
              <div class="mb-3">
                <label class="form-label small" for="sso_client_secret">{esc(translate("sso.client_secret", lang))}</label>
                <input class="form-control form-control-sm" id="sso_client_secret" name="client_secret"
                       type="password" autocomplete="new-password"
                       placeholder="{esc("••••••••" if has_secret else "")}"
                       {"disabled" if secret_from_env else ""}>
                <div class="form-text">{esc(secret_state)} {esc(translate("sso.secret_keep_help", lang))}</div>
              </div>
              {_text_field("scopes", translate("sso.scopes", lang),
                               scopes, translate("sso.scopes_help", lang))}
              <div class="d-flex align-items-center gap-2 mt-3">
                <button type="button" class="btn btn-outline-secondary btn-sm" id="btnTestOIDC">
                  <i class="bi bi-broadcast me-1" aria-hidden="true"></i>{esc(translate("sso.test_oidc", lang))}
                </button>
              </div>
              <div id="oidcTestResult" class="mt-2" style="display:none"{test_labels}></div>"""

    if saml_ok:
        base = base_url.rstrip("/") if base_url else ""
        saml_endpoints_block = (
            f"""
              <div class="mb-3">
                <label class="form-label small">{esc(translate("sso.saml_acs_url", lang))}</label>
                <div class="form-control form-control-sm font-monospace text-truncate"
                     title="{esc(base + '/sso/saml/acs')}">{esc(base + '/sso/saml/acs')}</div>
                <div class="form-text">{esc(translate("sso.saml_acs_help", lang))}</div>
              </div>
              <div class="mb-3">
                <label class="form-label small">{esc(translate("sso.saml_metadata_url", lang))}</label>
                <div class="form-control form-control-sm font-monospace text-truncate"
                     title="{esc(base + '/sso/saml/metadata')}">{esc(base + '/sso/saml/metadata')}</div>
                <div class="form-text">{esc(translate("sso.saml_metadata_help", lang))}</div>
              </div>"""
            if base
            else ""
        )
        saml_state = (
            translate("sso.saml_active_help", lang)
            if saml_on and not disabled_by_env
            else translate("sso.saml_off_help", lang)
        )
        saml_notice = f"""
              <div class="alert alert-secondary d-flex align-items-start gap-2" role="note">
                <i class="bi bi-info-circle-fill" aria-hidden="true"></i>
                <div>{esc(saml_state)}</div>
              </div>"""
    else:
        saml_endpoints_block = ""
        saml_notice = f"""
              <div class="alert alert-secondary d-flex align-items-start gap-2" role="note">
                <i class="bi bi-info-circle-fill" aria-hidden="true"></i>
                <div>{esc(translate("sso.saml_unavailable", lang))}</div>
              </div>"""

    saml_tab = f"""
              {saml_notice}
              {saml_endpoints_block}
              {_text_field("saml_idp_entity_id", translate("sso.idp_entity_id", lang),
                               idp_entity_id, "", "", disabled_field=not saml_ok)}
              {_text_field("saml_idp_sso_url", translate("sso.idp_sso_url", lang),
                               idp_sso_url, "", "", disabled_field=not saml_ok)}
              {_text_field("saml_idp_cert", translate("sso.idp_cert", lang),
                               idp_cert, translate("sso.idp_cert_help", lang), "", disabled_field=not saml_ok)}
              <div class="d-flex align-items-center gap-2 mt-3">
                <button type="button" class="btn btn-outline-secondary btn-sm" id="btnTestSAML"{"" if saml_ok else " disabled"}>
                  <i class="bi bi-broadcast me-1" aria-hidden="true"></i>{esc(translate("sso.test_saml", lang))}
                </button>
              </div>
              <div id="samlTestResult" class="mt-2" style="display:none"{test_labels}></div>"""

    return f"""
          {env_notice}
          <p class="text-secondary small">{esc(translate("sso.intro", lang))}</p>
          <div class="alert alert-secondary d-flex align-items-start gap-2" role="note">
            <i class="bi bi-hdd-network" aria-hidden="true"></i>
            <div>{esc(translate("sso.tunnel_warning", lang))}</div>
          </div>
          <form method="post" action="/actions/sso">
            <input type="hidden" name="password_enabled" value="0">
            <input type="hidden" name="oidc_enabled" value="0">
            <input type="hidden" name="saml_enabled" value="0">
            <div class="card mb-3 bg-body-tertiary border-secondary-subtle">
              <div class="card-body p-3">
                <label class="form-label small fw-semibold text-secondary mb-2 d-block">{esc(translate("auth.authentication", lang))}</label>
                <div class="form-check form-switch mb-2">
                  <input class="form-check-input" type="checkbox" id="sso_password_enabled" name="password_enabled" value="1"{' checked' if password_on else ''}>
                  <label class="form-check-label small" for="sso_password_enabled">{esc(translate("sso.enable_password", lang))}</label>
                  <div class="form-text mt-0">{esc(translate("sso.enable_password_help", lang))}</div>
                </div>
                <div class="form-check form-switch mb-2">
                  <input class="form-check-input" type="checkbox" id="sso_oidc_enabled" name="oidc_enabled" value="1"{' checked' if oidc_on else ''}>
                  <label class="form-check-label small" for="sso_oidc_enabled">{esc(translate("sso.enable_oidc", lang))}</label>
                </div>
                <div class="form-check form-switch">
                  <input class="form-check-input" type="checkbox" id="sso_saml_enabled" name="saml_enabled" value="1"{' checked' if saml_on else ''}{'' if saml_ok else ' disabled'}>
                  <label class="form-check-label small" for="sso_saml_enabled">{esc(translate("sso.enable_saml", lang))}</label>
                </div>
              </div>
            </div>
            {_text_field("base_url", translate("sso.base_url", lang),
                             base_url, translate("sso.base_url_help", lang),
                             translate("sso.base_url_placeholder", lang))}
            {_text_field("allowed_domains", translate("sso.allowed_domains", lang),
                             allowed_domains,
                             translate("sso.allowlist_help", lang), translate("sso.allowed_domains_placeholder", lang))}
            {_text_field("allowed_emails", translate("sso.allowed_emails", lang),
                             allowed_emails, "", translate("sso.allowed_emails_placeholder", lang))}
            <ul class="nav nav-tabs mb-3" role="tablist">
              <li class="nav-item" role="presentation">
                <button class="nav-link active" type="button" role="tab"
                        data-bs-toggle="tab" data-bs-target="#oidcTab"
                        aria-controls="oidcTab" aria-selected="true">{esc(translate("sso.tab_oidc", lang))}</button>
              </li>
              <li class="nav-item" role="presentation">
                <button class="nav-link" type="button" role="tab"
                        data-bs-toggle="tab" data-bs-target="#samlTab"
                        aria-controls="samlTab" aria-selected="false">{esc(translate("sso.tab_saml", lang))}</button>
              </li>
            </ul>
            <div class="tab-content">
              <div class="tab-pane fade show active" id="oidcTab" role="tabpanel">{oidc_tab}
              </div>
              <div class="tab-pane fade" id="samlTab" role="tabpanel">{saml_tab}
              </div>
            </div>
            <hr>
            <div class="mb-3">
              <label class="form-label small" for="sso_current_password">{esc(translate("sso.current_password", lang))}</label>
              <input class="form-control form-control-sm" id="sso_current_password" name="current_password"
                     type="password" autocomplete="current-password" required>
              <div class="form-text">{esc(translate("sso.current_password_help", lang))}</div>
            </div>
            <button class="btn btn-primary w-100" type="submit">
              <i class="bi bi-save me-1" aria-hidden="true"></i>{esc(translate("sso.save", lang))}
            </button>
          </form>
          {inline_script(SSO_TEST_SCRIPT)}"""



def render_dashboard(
    *,
    # The six cards, in the contract order. All optional in the signature: whoever
    # calls without one of them -- a test, a script -- still draws the page, with
    # the card in the empty state, which is the correct behavior.
    connections: Optional[List[Any]] = None,
    combos: Optional[List[Dict[str, Any]]] = None,
    keys: Optional[List[Any]] = None,
    models: Optional[List[Any]] = None,
    cron: Optional[Dict[str, Any]] = None,
    gateway: Optional[Dict[str, Any]] = None,
    db_path: str = "",
    router_url: str = "",
    current_user: str = "",
    is_default_password: bool = False,
    refresh_margin: int = 900,
    auth_from_env: bool = False,
    flash: Optional[Dict[str, str]] = None,
    lang: str = DEFAULT_LANGUAGE,
    # The request query, from which the page of each grid comes (`?page_models=2`).
    # When absent, every grid opens on the first page.
    query: Optional[Dict[str, List[str]]] = None,
    # State that only one of the gateways produces. It arrives by name so that the
    # SAME signature serves all three `web.py`; what this dashboard does not use
    # stays blank and does not appear on the screen.
    models_state: str = "ok",
    unread: Any = (),
    model_states: Optional[Dict[str, str]] = None,
    team_aliases: Optional[Dict[str, str]] = None,
    findings: Optional[List[Dict[str, Any]]] = None,
    counters: Optional[Dict[str, Any]] = None,
    # `proxy` is the spelling one sibling's `web.py` uses for the gateway. Both
    # point to the same state, and the second one goes away when `web.py` converges.
    proxy: Optional[Dict[str, Any]] = None,
    # SSO state for the configuration screen, in the three spellings the `web.py`
    # files still use. All optional: with none of them, the modal appears in the
    # off state, which is correct for a dashboard with no SSO configured.
    sso_view: Optional[Dict[str, Any]] = None,
    sso: Any = None,
    sso_config: Optional[Dict[str, str]] = None,
    sso_has_secret: bool = False,
    sso_secret_from_env: bool = False,
    sso_disabled_by_env: bool = False,
    sso_callback_url: str = "",
    asks_current_password: bool = True,
) -> str:
    """Builds the full dashboard page, with all the data already embedded."""
    lang = normalize_language(lang)
    connections = connections or []
    combos = combos or []
    keys = keys or []
    models = models or []
    cron = cron or {}
    counters = counters or {}
    findings = findings or []
    model_states = model_states or {}
    gateway = gateway or proxy or {}
    # Refused is not silent: an offline card says what the last cycle was told.
    refusal = "; ".join(str(e) for e in counters.get("errors") or [])
    if refusal and not gateway.get("online"):
        gateway = dict(gateway, error=refusal[:160])
    router_url = router_url or gateway.get("url") or ""
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    if "unknown" not in counters and counters.get("errors") and not counters.get("keys"):
        # The last cycle could not read the keys; the tables below are read live.
        counters = dict(counters, keys=len(keys), teams=len(team_aliases or {}),
                        expiring="—", limit_findings="—")
    metrics = "".join([
        metric_card(translate("metric.virtual_keys", lang), counters.get("keys", 0), "bi-key", "text-info"),
        metric_card(translate("metric.teams", lang), counters.get("teams", 0), "bi-people", "text-primary"),
        metric_card(translate("metric.expiring", lang), counters.get("expiring", 0),
                    "bi-clock-history", "text-warning"),
        metric_card(translate("metric.limit_findings", lang), counters.get("limit_findings", 0),
                    "bi-sliders", "text-danger"),
    ])

    connections_table = render_connections_table(connections, model_states, lang, query)
    keys_table = render_keys_table(keys, refresh_margin, lang, team_aliases, query)
    models_table = render_models_table(
        models, model_states, lang, models_state, query)
    combos_table = render_combos_table(combos, lang, query)
    if models_state == "unreachable":  # connections are grouped from the models
        connections_table = empty_state(translate("models.unreachable", lang))
    if "keys" in unread:  # "none issued" would be a claim about a list nobody read
        keys_table = empty_state(translate("keys.unreachable", lang))
    if "combos" in unread:
        combos_table = empty_state(translate("combos.unreachable", lang))
    sso_modal_body = render_sso_modal(sso, lang)

    return f"""<!DOCTYPE html>
<html lang="{esc(lang)}" data-bs-theme="dark">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="robots" content="noindex, nofollow">
  <link rel="icon" href="{FAVICON}">
  <title>{PRODUCT_NAME}</title>
  {cdn_stylesheet(BOOTSTRAP_CSS)}
  {cdn_stylesheet(BOOTSTRAP_ICONS)}
  {cdn_stylesheet(FLAG_ICONS)}
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link rel="stylesheet" href="{GOOGLE_FONTS}">
  {language_script()}
  <style>
    /* ------------------------------------------------------------------
       Visual identity: the three dashboards of the RTKSync family have the
       SAME structure and the SAME stylesheet. What changes is the value of
       the nine color roles, and they all live in identity.py.
       Swapping the product means swapping that file, nothing else.
       ------------------------------------------------------------------ */
    :root {{
{theme_tokens()}
    }}
    body {{ background: var(--bg); color: var(--text); }}
    .card {{ background: var(--surface); border: 1px solid var(--line); }}
    .card-header {{ background: var(--surface-2); border-bottom: 1px solid var(--line); font-weight: 600; }}
    .metric .metric-label {{ font-size: .78rem; text-transform: uppercase; letter-spacing: .06em; color: var(--text-dim); }}
    .metric .metric-value {{ font-size: 2rem; font-weight: 700; line-height: 1.2; margin-top: .35rem; }}
    .provider-chip {{ background: var(--surface-2); border: 1px solid var(--line); border-radius: .35rem;
                      padding: .15rem .5rem; font-family: var(--bs-font-monospace); font-size: .78rem;
                      text-transform: uppercase; }}
    .table-dark {{ --bs-table-bg: transparent; --bs-table-border-color: var(--line); }}
    /* The brand is a WHITE icon over a light tone of the theme itself. The
       two-color gradient made the three screens look like the same brand in
       different colors; with a distinct icon shape and a discreet background,
       the drawing identifies the product, and the color is left to the theme. */
    .brand-mark {{ width: 2.25rem; height: 2.25rem; display: grid; place-items: center; border-radius: .5rem;
                   background: color-mix(in srgb, var(--brand-b) 22%, transparent);
                   border: 1px solid color-mix(in srgb, var(--brand-b) 45%, transparent);
                   color: #fff; font-size: 1.15rem; }}
    .list-group-item {{ background: var(--surface); color: var(--text); border-color: var(--line); }}
    .accordion-item, .accordion-button {{ background: var(--surface); color: var(--text); }}
    .accordion-button:not(.collapsed) {{ background: var(--surface-2); color: #fff; box-shadow: none; }}
    .cron-log {{ white-space: pre-wrap; word-break: break-word; font-size: .8rem; color: var(--text-dim);
                 background: var(--bg); border: 1px solid var(--line); border-radius: .35rem; padding: .6rem; }}
    /* The primary button follows the product accent, instead of Bootstrap's fixed
       blue: otherwise the three change backgrounds and keep the same button, which
       makes the identity look accidental. */
    .btn-primary {{ --bs-btn-bg: var(--accent); --bs-btn-border-color: var(--accent);
                    --bs-btn-hover-bg: var(--accent-2); --bs-btn-hover-border-color: var(--accent-2);
                    --bs-btn-active-bg: var(--accent-2); --bs-btn-active-border-color: var(--accent-2);
                    --bs-btn-color: var(--bg); --bs-btn-hover-color: var(--bg); --bs-btn-active-color: var(--bg); }}
    a {{ color: var(--accent-2); }}
    a:hover {{ color: var(--accent); }}
    /* Tabs of the federated access modal: painted with the tokens that already
       exist, never with new ones -- one extra token here would be a component only
       one dashboard knows how to draw. Bootstrap leaves the inactive tab almost
       invisible on a dark surface, and the active one with the page's own border. */
    .nav-tabs {{ border-bottom-color: var(--line); }}
    .nav-tabs .nav-link {{ color: var(--text-dim); }}
    .nav-tabs .nav-link.active {{ background: var(--surface-2); color: var(--text);
                                  border-color: var(--line) var(--line) var(--surface-2); }}
    .form-control, .form-control:focus {{ background: var(--bg); color: var(--text);
                                          border-color: var(--line); box-shadow: none; }}
    /* Page bar of each grid. Bootstrap draws a light pagination, which is
       unreadable on the dashboard's dark surface. */
    .pagination-bar {{ border-top: 1px solid var(--line); }}
    .pagination {{ --bs-pagination-bg: var(--surface); --bs-pagination-color: var(--accent-2);
                   --bs-pagination-border-color: var(--line);
                   --bs-pagination-hover-bg: var(--surface-2); --bs-pagination-hover-color: var(--accent);
                   --bs-pagination-hover-border-color: var(--line);
                   --bs-pagination-focus-bg: var(--surface-2); --bs-pagination-focus-color: var(--accent);
                   --bs-pagination-active-bg: var(--accent); --bs-pagination-active-border-color: var(--accent);
                   --bs-pagination-active-color: var(--bg);
                   --bs-pagination-disabled-bg: var(--surface); --bs-pagination-disabled-color: var(--text-dim);
                   --bs-pagination-disabled-border-color: var(--line); }}
    /* Header action bar: all controls with the SAME height. The language selector
       carries only the flag, an element with its own height; with no text beside
       it to define the line, it stretched the button. */
    .action-bar {{ display: flex; align-items: stretch; gap: .5rem; }}
    .action-bar > * {{ display: flex; align-items: center; }}
    .action-bar .btn {{ height: 2rem; padding-top: 0; padding-bottom: 0;
                         display: inline-flex; align-items: center; line-height: 1; }}
    .action-bar .fi {{ line-height: 1; }}
    /* The domain table has seven columns, and with no declared width the browser
       splits them by content: the column with the longest sentence got the smallest
       slice and broke into four lines, while "Type" and "Status", of fixed width,
       had space to spare. Declaring the split solves it at the source, and
       `table-layout: fixed` makes the browser respect it instead of recalculating. */
    .domain-table {{ table-layout: fixed; }}
    .domain-table th, .domain-table td {{ padding: .6rem .5rem; vertical-align: top; }}
    /* With table-layout:fixed the column width is law, and text-nowrap
       (white-space:nowrap!important) without overflow:hidden neither cuts nor
       wraps: the excess is drawn OVER the neighboring column. That is how the
       expiry showed up written over the refresh date. Truncating with an ellipsis
       keeps the line readable; the full text is in the (i) button of the row. */
    .domain-table td, .domain-table th {{ overflow: hidden; text-overflow: ellipsis; }}
    /* The header must not break mid-word ("Detail" / "s"). */
    .domain-table th {{ white-space: nowrap; }}
    .domain-table col.c-provider    {{ width: 8rem; }}
    .domain-table col.c-name        {{ width: auto; }}
    .domain-table col.c-type        {{ width: 9.5rem; }}
    .domain-table col.c-status      {{ width: 9.5rem; }}
    .domain-table col.c-expiry    {{ width: 11rem; }}
    .domain-table col.c-renewal   {{ width: 10.5rem; }}
    .domain-table col.c-detail     {{ width: 5.5rem; }}
    /* The provider name is a long identifier with no spaces
       (openai-compatible-chat-ollama-local): without this it overflows the column
       or forces the whole table to scroll horizontally. */
    .domain-table .provider-chip {{ display: inline-block; max-width: 100%;
                                       overflow-wrap: anywhere; white-space: normal; }}
    .domain-table .diagnostics {{ overflow-wrap: anywhere; }}
    /* On a narrow screen the table scrolls on its own, instead of squeezing the
       columns until the text becomes one word per line. */
    @media (max-width: 1200px) {{
      .domain-table {{ min-width: 68rem; }}
    }}
  </style>
</head>
<body>
  <div class="container-xl py-4">

    {render_flash(flash)}
    {render_security_banner(is_default_password, lang)}

    <header class="d-flex flex-wrap align-items-center justify-content-between gap-3 mb-4">
      <div class="d-flex align-items-center gap-3">
        <span class="brand-mark"><i class="bi {PRODUCT_ICON}" aria-hidden="true"></i></span>
        <div>
          <h1 class="h4 mb-0">{PRODUCT_NAME}</h1>
          <p class="text-secondary small mb-0 font-monospace">
            {esc(router_url or translate("app.gateway_unset", lang))}
          </p>
        </div>
      </div>
      <div class="action-bar">
        {render_language_switcher(lang)}
        <form method="post" action="/actions/cron" class="m-0">
          <button class="btn btn-primary btn-sm" type="submit">
            <i class="bi bi-arrow-repeat me-1" aria-hidden="true"></i>{esc(translate("action.sync_now", lang))}
          </button>
        </form>
        <button class="btn btn-outline-light btn-sm" type="button"
                data-bs-toggle="modal" data-bs-target="#modalSSO">
          <i class="bi bi-gear me-1" aria-hidden="true"></i>{esc(translate("action.settings", lang))}
        </button>
        <form method="post" action="/logout" class="m-0">
          <button class="btn btn-outline-light btn-sm" type="submit">
            <i class="bi bi-box-arrow-right me-1" aria-hidden="true"></i>{esc(translate("auth.logout", lang))}
          </button>
        </form>
      </div>
    </header>

    <div class="row g-3 mb-4">{metrics}
    </div>

    <!-- The six cards, in the order agreed for the three dashboards:
         1 gateway connection - 2 scheduler - 3 monitored connections
         4 virtual keys - 5 registered models - 6 resilience combos -->
    <div class="row g-3 mb-4">
      <div class="col-lg-6">{render_gateway_card(gateway, db_path, lang)}</div>
      <div class="col-lg-6">{render_cron_card(cron, lang)}</div>
    </div>

    <div class="card mb-4">
      <div class="card-header d-flex align-items-center justify-content-between">
        <span class="d-inline-flex align-items-center gap-2">
          <i class="bi bi-list-check" aria-hidden="true"></i>{esc(translate("connections.title", lang))}
        </span>
        <span class="badge text-bg-dark">{len(connections)}</span>
      </div>
      {connections_table}
    </div>

    <div class="card mb-4">
      <div class="card-header d-flex align-items-center justify-content-between">
        <span class="d-inline-flex align-items-center gap-2">
          <i class="bi bi-key" aria-hidden="true"></i>{esc(translate("keys.title", lang))}
        </span>
        <span class="badge text-bg-dark">{len(keys)}</span>
      </div>
      {keys_table}
    </div>

    <div class="card mb-4">
      <div class="card-header d-flex align-items-center justify-content-between">
        <span class="d-inline-flex align-items-center gap-2">
          <i class="bi bi-cpu" aria-hidden="true"></i>{esc(translate("models.title", lang))}
        </span>
        <span class="badge text-bg-dark">{len(models)}</span>
      </div>
      {models_table}
    </div>

    <div class="card mb-4">
      <div class="card-header d-flex align-items-center justify-content-between">
        <span class="d-inline-flex align-items-center gap-2">
          <i class="bi bi-diagram-3" aria-hidden="true"></i>{esc(translate("combos.title", lang))}
        </span>
        <span class="badge text-bg-dark">{len(combos)}</span>
      </div>
      {combos_table}
    </div>

    <footer class="d-flex flex-wrap justify-content-between gap-2 text-secondary small pb-3">
      <span>
        <i class="bi bi-person-circle me-1" aria-hidden="true"></i>{esc(translate("footer.signed_in", lang))}
        <span class="font-monospace">{esc(current_user)}</span>
        <button class="btn btn-link btn-sm p-0 ms-2 align-baseline text-secondary"
                data-bs-toggle="modal" data-bs-target="#credentialsModal">
          <i class="bi bi-key me-1" aria-hidden="true"></i>{esc(translate("action.change_credentials", lang))}
        </button>
      </span>
      <span>
        <i class="bi bi-clock-history me-1" aria-hidden="true"></i>{esc(translate("footer.generated", lang))}
        <span class="font-monospace">{esc(generated_at)}</span>
      </span>
    </footer>
    {pathbit_footer()}
  </div>

  <div class="modal fade" id="historyModal" tabindex="-1" aria-hidden="true">
    <div class="modal-dialog modal-lg modal-dialog-centered modal-dialog-scrollable">
      <div class="modal-content">
        <div class="modal-header">
          <h2 class="modal-title h6 d-inline-flex align-items-center gap-2">
            <i class="bi bi-list-columns-reverse" aria-hidden="true"></i>{esc(translate("cron.title", lang))}
          </h2>
          <button type="button" class="btn-close" data-bs-dismiss="modal"
                  aria-label="{esc(translate("action.close", lang))}"></button>
        </div>
        <div class="modal-body">{render_cron_history(cron.get("history") or [], lang)}
        </div>
      </div>
    </div>
  </div>

  <div class="modal fade" id="modalSSO" tabindex="-1" aria-hidden="true">
    <div class="modal-dialog modal-lg modal-dialog-centered modal-dialog-scrollable">
      <div class="modal-content">
        <div class="modal-header">
          <h2 class="modal-title h6 d-inline-flex align-items-center gap-2">
            <i class="bi bi-shield-check" aria-hidden="true"></i>{esc(translate("sso.title", lang))}
          </h2>
          <button type="button" class="btn-close" data-bs-dismiss="modal"
                  aria-label="{esc(translate("action.close", lang))}"></button>
        </div>
        <div class="modal-body">{sso_modal_body}
        </div>
      </div>
    </div>
  </div>

  <div class="modal fade" id="credentialsModal" tabindex="-1" aria-hidden="true">
    <div class="modal-dialog modal-dialog-centered">
      <div class="modal-content">
        <div class="modal-header">
          <h2 class="modal-title h6 d-inline-flex align-items-center gap-2">
            <i class="bi bi-shield-lock" aria-hidden="true"></i>{esc(translate("auth.title", lang))}
          </h2>
          <button type="button" class="btn-close" data-bs-dismiss="modal"
                  aria-label="{esc(translate("action.close", lang))}"></button>
        </div>
        <div class="modal-body">{render_credentials_modal(auth_from_env, lang, asks_current_password)}
        </div>
      </div>
    </div>
  </div>

  {cdn_script(JQUERY_JS)}
  {cdn_script(BOOTSTRAP_JS)}
  {inline_script(DASHBOARD_SCRIPT)}
</body>
</html>"""
