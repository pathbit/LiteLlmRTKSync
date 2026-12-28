"""Messages the engine writes and a person reads on the page.

The engine does not know who will read what it says, so a message keeps its
translation key: its value is the text in the default language, which is what
the log, `--status` and the JSON routes show, and the page asks for it in its
own language.
"""

from typing import Any, Iterable

from .i18n import DEFAULT_LANGUAGE, translate


class Message(str):
    """A sentence from the translation catalogs; its parameters may be messages too."""

    def __new__(cls, key: str, **params: Any) -> "Message":
        self = super().__new__(cls, translate(key, DEFAULT_LANGUAGE, **params))
        self.key, self.params = key, params
        return self

    def in_language(self, lang: str) -> str:
        return translate(self.key, lang, **{name: in_language(value, lang) for name, value in self.params.items()})


class Joined(str):
    """Messages and plain text in a row, each translated on its own."""

    def __new__(cls, parts: Iterable[str], separator: str = ": ") -> "Joined":
        parts = [part if isinstance(part, str) else str(part) for part in parts]
        self = super().__new__(cls, separator.join(parts))
        self.parts, self.separator = parts, separator
        return self

    def in_language(self, lang: str) -> str:
        return self.separator.join(in_language(part, lang) for part in self.parts)


def in_language(value: Any, lang: str) -> Any:
    """`value` as a page in `lang` shows it; anything that is not a message is left as it is."""
    translated = getattr(value, "in_language", None)
    return translated(lang) if translated else value


def localized(data: Any, lang: str) -> Any:
    """A copy of nested dictionaries and lists with every message in `lang`."""
    if isinstance(data, dict):
        return {name: localized(value, lang) for name, value in data.items()}
    if isinstance(data, list):
        return [localized(item, lang) for item in data]
    return in_language(data, lang)
