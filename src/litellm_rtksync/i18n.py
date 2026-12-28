"""Internacionalização da interface do painel.

Idioma padrão: português (pt-br). Inglês e espanhol são opcionais e escolhidos
pelo seletor de bandeiras no topo do painel e no cabeçalho do login. A escolha é
persistida em SQLite (ver prefs.py), em cookies e em localStorage/sessionStorage,
sobrevivendo a troca de navegador, reinicializações e limpezas de sessão.

Os catálogos de tradução ficam armazenados em arquivos JSON em `locales/*.json`,
sendo carregados dinamicamente na inicialização e sob demanda via
`recarrega_traducoes()`.

Chave ausente numa tradução cai para o padrão, nunca para a chave crua.

O catálogo é o mesmo texto nos três irmãos. O nome do produto e o do gateway
nunca são escritos aqui: entram por interpolação a partir de `identity.py`,
que é o único arquivo onde eles moram.
"""

import json
import pathlib
from typing import Dict

from .identity import PRODUCT_LABELS, GATEWAY_NAME

DEFAULT_LANGUAGE = "pt"

# Código do idioma -> (rótulo nativo, classe de bandeira do flag-icons)
LANGUAGES: Dict[str, tuple] = {
    "pt": ("Português", "fi-br"),
    "en": ("English", "fi-us"),
    "es": ("Español", "fi-es"),
}

LOCALES_DIR = pathlib.Path(__file__).resolve().parent / "locales"


def load_catalog(language: str) -> Dict[str, str]:
    """Carrega o catálogo do arquivo JSON, interpolando o gateway de identity.py."""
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
    """Carrega todos os idiomas suportados do disco."""
    translations: Dict[str, Dict[str, str]] = {}
    for code in LANGUAGES:
        translations[code] = load_catalog(code)
    return translations


TRANSLATIONS: Dict[str, Dict[str, str]] = load_all_translations()


def reload_translations() -> None:
    """Recarrega os catálogos JSON do disco em tempo de execução."""
    global TRANSLATIONS
    fresh = load_all_translations()
    for lang, catalog in fresh.items():
        if catalog:
            TRANSLATIONS[lang] = catalog


def normalize_language(code: str) -> str:
    """Normaliza um código de idioma para um dos suportados, caindo no padrão."""
    if not code:
        return DEFAULT_LANGUAGE
    base = str(code).strip().lower().replace("_", "-").split("-")[0]
    return base if base in LANGUAGES else DEFAULT_LANGUAGE


def translate(key: str, lang: str = DEFAULT_LANGUAGE, **params) -> str:
    """Traduz uma chave, com fallback para o idioma padrão e interpolação opcional."""
    lang = normalize_language(lang)
    # O rótulo do produto vem primeiro: são as poucas chaves que dependem do que
    # ESTE gateway faz, e elas moram em identity.py justamente para que o
    # catálogo possa ser o mesmo texto nos três irmãos.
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
