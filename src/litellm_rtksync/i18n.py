"""Internationalization of the dashboard interface.

Default language: Portuguese (pt-br). English and Spanish are optional and
chosen through the flag selector at the top of the dashboard and in the login
header. The choice is persisted in SQLite (see prefs.py), in cookies and in
localStorage/sessionStorage, surviving a browser change, restarts and session
cleanups.

The translation catalogs are stored as JSON files in `locales/*.json` and are
loaded dynamically at startup and on demand via `reload_translations()`.

A key missing from a translation falls back to the default, never to the raw key.

The catalog is the same text in all three siblings. The product name and the
gateway name are never written here: they come in by interpolation from
`identity.py`, which is the only file where they live.
"""

import json
import pathlib
from typing import Dict

from .identity import PRODUCT_LABELS, GATEWAY_NAME

DEFAULT_LANGUAGE = "pt"

# Language code -> (native label, flag-icons flag class)
LANGUAGES: Dict[str, tuple] = {
    "pt": ("Português", "fi-br"),
    "en": ("English", "fi-us"),
    "es": ("Español", "fi-es"),
}

LOCALES_DIR = pathlib.Path(__file__).resolve().parent / "locales"


def load_catalog(language: str) -> Dict[str, str]:
    """Loads the catalog from the JSON file, interpolating the gateway from identity.py."""
    path = LOCALES_DIR / f"{language}.json"
    if path.is_file():
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
                return {
                    k: str(v).replace("{GATEWAY_NAME}", GATEWAY_NAME)
                    for k, v in raw.items()
                }
        except Exception:
            pass
    return {}


def load_all_translations() -> Dict[str, Dict[str, str]]:
    """Loads all supported languages from disk."""
    translations: Dict[str, Dict[str, str]] = {}
    for code in LANGUAGES:
        translations[code] = load_catalog(code)
    return translations


TRANSLATIONS: Dict[str, Dict[str, str]] = load_all_translations()


def reload_translations() -> None:
    """Reloads the JSON catalogs from disk at runtime."""
    global TRANSLATIONS
    fresh = load_all_translations()
    for lang, catalog in fresh.items():
        if catalog:
            TRANSLATIONS[lang] = catalog


def normalize_language(code: str) -> str:
    """Normalizes a language code to a supported one, falling back to the default."""
    if not code:
        return DEFAULT_LANGUAGE
    base = str(code).strip().lower().replace("_", "-").split("-")[0]
    return base if base in LANGUAGES else DEFAULT_LANGUAGE


def translate(key: str, lang: str = DEFAULT_LANGUAGE, **params) -> str:
    """Translates a key, with fallback to the default language and optional interpolation."""
    lang = normalize_language(lang)
    # The product label comes first: these are the few keys that depend on what
    # THIS gateway does, and they live in identity.py precisely so that the
    # catalog can be the same text in all three siblings.
    text = PRODUCT_LABELS.get(lang, {}).get(key)
    if text is None:
        text = TRANSLATIONS.get(lang, {}).get(key)
    if text is None:
        text = PRODUCT_LABELS.get(DEFAULT_LANGUAGE, {}).get(key)
    if text is None:
        text = TRANSLATIONS.get(DEFAULT_LANGUAGE, {}).get(key)
    if text is None:
        text = PRODUCT_LABELS.get("en", {}).get(key)
    if text is None:
        text = TRANSLATIONS.get("en", {}).get(key, key)
    if params:
        try:
            return text.format(**params)
        except (KeyError, IndexError):
            return text
    return text
