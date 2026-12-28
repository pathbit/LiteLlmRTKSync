#!/usr/bin/env python3
"""Language gate: fail when Portuguese comes back in names or code, or when a
document lacks one of its translations.

Twin of the Node gate of the kits (scripts/check-language.mjs in AgentModelKit).
Both read language-words.json (shared rules, the same file everywhere) and
language-config.json (per repository) and must print the same bytes for the
same tree, so every change here goes there too. Python 3.9+, no dependencies.

Usage: python3 tools/check_language.py [ROOT] [--config FILE] [--words FILE]
                         [--rules paths,code,docs,parity] [--only GLOB]
                         [--exclude GLOB] [--summary] [--max N]

Rules
  path    a folder or file name holds a Portuguese word
  name    an identifier, key, id or path written in code or text does
  text    a comment, string or prose line is Portuguese
  parity  a document lacks pt-BR or es, or a translation does not match it

Configuration keys (JSON; a key starting with _ is a comment):
  layout            [{source, translation}] with {lang} {dir} {name} {ext} {rest}
  vendored, vendored_except, exempt   globs: not read and not named
  content_exempt, parity_exempt       globs
  legacy_files, legacy_names          legacy modules, and old names that
                                      documents may quote in code spans
  allowed_terms, allowed_names, allowed_strings, allowed_lines
                                      what is not Portuguese here

Text is judged whole and again piece by piece (a trailing comment, a quoted
string, an HTML text node, a table cell), so one Portuguese word cannot hide
behind the code around it. Words in text that look like code (snake_case,
camelCase, a.b, .selector, --flag, {placeholder}, NAME=, a SQL table) are
judged as names. A comment that says legacy-name exempts its line and the next.
Exit status: 0 clean, 1 findings, 2 cannot run.
"""
import argparse
import functools
import json
import os
import re
import subprocess
import sys
import unicodedata

LANGUAGES = ("pt-BR", "es")
RULES = ("path", "name", "text", "parity")
GROUPS = ("paths", "code", "docs", "parity")
CONFIG_KEYS = (
    "name", "layout", "vendored", "vendored_except", "exempt", "content_exempt",
    "parity_exempt", "legacy_files", "legacy_names", "allowed_terms", "allowed_names",
    "allowed_strings", "allowed_lines",
)

# The pragma counts only in a comment and only as a whole word, so a file name
# such as legacy-names.mjs does not switch the check off.
PRAGMA = re.compile(r"(?<![A-Za-z0-9_])(?<![A-Za-z0-9_]-)legacy-name(?![A-Za-z0-9_])(?!-[A-Za-z0-9_])")
COMMENT_MARK = re.compile(r"#|//|/\*|<!--|\A[ \t]*\*")

# --- words -----------------------------------------------------------------

LOWER = r"a-z\u00df-\u00f6\u00f8-\u00ff"
UPPER = r"A-Z\u00c0-\u00d6\u00d8-\u00de"
LATIN = r"A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u00ff"
RUN = re.compile("[" + LATIN + "]+")
# APIs, EXPORTed, TERMINALinfo: an English ending stays with the capitals.
PART = re.compile("[{U}]{{2,}}(?:s|es|ed|d|ing|er|ers|able|info)(?![{L}])|[{U}]+(?![{L}])|[{U}]?[{L}]+|[{U}]+".format(
    U=UPPER, L=LOWER))
MARKS = re.compile(r"[\u0300-\u036f]")
# A tilde or cedilla counts inside a word, next to another letter: a character
# class that only lists accented letters is not Portuguese.
MARKED = r"[\u00c3\u00c7\u00d5\u00e3\u00e7\u00f5]"
ANY_MARKED = re.compile(MARKED)
# The neighbour must be a plain letter, so a table of accented letters is not a word.
MARKED_IN_WORD = re.compile(MARKED + "[A-Za-z]|[A-Za-z]" + MARKED)
ACCENT = re.compile(r"[\u00c0-\u00c2\u00c9\u00ca\u00cd\u00d3\u00d4\u00da\u00e0-\u00e2\u00e9\u00ea\u00ed\u00f3\u00f4\u00fa]")
INFINITIVE = ("ar", "er", "ir")

EMAIL = re.compile(r"(?<![A-Za-z0-9._%+\-])[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
# Removed from a line before it is read as prose.
NOISE = [
    re.compile(r"(?<![A-Za-z])(?:e\.g\.|i\.e\.|a\.k\.a\.|E\.g\.|I\.e\.)"),
    re.compile(r"(?<![A-Za-z0-9+.\-])[A-Za-z][A-Za-z0-9+.\-]*://[^ \t\r\n\f\v\"'<>)\]`]*"),
    EMAIL,
    re.compile(r"(?<![A-Za-z0-9_.\-])[A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]+)*\.(?:com|br|org|net|io|dev|co|app)"
               r"(?![A-Za-z0-9_])[/A-Za-z0-9_.#?=&%\-]*"),
    re.compile(r"&(?:[A-Za-z]+|#[0-9]+|#x[0-9A-Fa-f]+);"),
    re.compile(r"sha(?:1|256|384|512)-[A-Za-z0-9+/]+={0,2}"),
    re.compile(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{4}-[0-9A-Fa-f]{12}"),
    re.compile(r"(?<![A-Za-z0-9_])[0-9A-Fa-f]{16,}(?![A-Za-z0-9_])"),
]
BLOB = re.compile(r"[A-Za-z0-9+/]{32,}={0,2}")

# --- names in text ---------------------------------------------------------

EXTENSION = re.compile(
    r"\.(?:md|mdc|mjs|cjs|js|ts|py|json|yml|yaml|toml|txt|sh|ps1|png|jpg|jpeg|gif|svg|ico|html|css|env|"
    r"lock|conf|cfg|ini|log|db|sqlite|pem|key|crt|xml|csv|zip|gz|tgz|pdf|ignore|template|example)\Z")
LAST_SUFFIX = re.compile(r"(?<=[^/])\.[^./]*\Z")
TOKEN = re.compile(r"[^ \t\r\n\f\v\"'`()<>\[\]{},;|*=]+")
TRAILING = re.compile(r"(?<![.:!?])[.:!?]+\Z")
IDENTIFIER_LIKE = re.compile(
    r"[#.]?[A-Za-z_$\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u00ff]"
    r"[A-Za-z0-9_$.:\-\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u00ff]*\Z")
ATTRIBUTE = re.compile(
    r"(?<![A-Za-z0-9_\-])(?:id|class|name|for|data-[a-z0-9\-]+)=(?:\"([^\"<>\n]*)\"|'([^'<>\n]*)')")
# A string that is only a domain or an e-mail address is not a name.
ADDRESS = re.compile(r"(?:[A-Za-z0-9._%+\-]+@)?[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.(?:com|br|org|net|io|dev|co|app)\Z")
# Where letters and digits alternate: a hash or a hex number, not joined words.
ALTERNATION = re.compile(r"(?<=[A-Za-z])(?=[0-9])|(?<=[0-9])(?=[A-Za-z])")
SPACES = re.compile(r"[ \t\r\n\f\v]+")
# A git hash or another hex number: letters in it spell nothing.
HEX = re.compile(r"(?<![A-Za-z0-9])(?:0[xX][0-9A-Fa-f]+|[0-9A-Fa-f]{7,})(?![A-Za-z0-9])")
# What marks a word in prose as code.
CODE_LIKE = re.compile(r"[A-Za-z0-9]_[A-Za-z0-9]|[a-z\u00df-\u00ff][A-Z]|[A-Z]{2}[a-z]|[A-Za-z_]\.[A-Za-z_]|\A[.#][A-Za-z_]")
HEX_COLOR = re.compile(r"#(?:[0-9A-Fa-f]{3,4}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})\Z")
# Names that text refers to: $name, {name}, %(name)s, NAME= and SQL tables.
REFERENCES = [
    re.compile(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)"),
    re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)(?:[.!:][^{} \t]*)?\}"),
    re.compile(r"%\(([A-Za-z_][A-Za-z0-9_]*)\)"),
    re.compile(r"(?<![A-Za-z0-9_$.\-])([A-Z_][A-Z0-9_]+)=(?!=)"),
    re.compile(r"(?<![A-Za-z0-9_])(?:FROM|INTO|UPDATE|JOIN|TABLE|REFERENCES)(?:[ \t]+IF(?:[ \t]+NOT)?[ \t]+EXISTS)?"
               r"[ \t]+[\"'`\[]?([A-Za-z_][A-Za-z0-9_]*)"),
]
# Holes in a message, which must not count as words next to a lone one.
PLACEHOLDER = re.compile(
    r"%(?:\([^)\n]{0,100}\))?[-#0+]{0,5}[0-9]{0,5}(?:\.[0-9]{1,5})?[sdifrxXoeEgGc](?![A-Za-z])"
    r"|\$?\{[A-Za-z0-9_]*(?:[.!:][^{} \t]*)?\}"
    r"|\$[A-Za-z_][A-Za-z0-9_]*")


def html_comments(text):
    """Yield comment bodies on each line, including a final open comment."""
    lines = text.split("\n")
    for index, line in enumerate(lines):
        offset = 0
        while (start := line.find("<!--", offset)) != -1:
            start += 4
            end = line.find("-->", start)
            if end == -1:
                if index == len(lines) - 1:
                    yield line[start:]
                break
            yield line[start:end]
            offset = end + 3


def html_text(text):
    """Yield nonempty text between adjacent angle brackets on one line."""
    for part in text.split(">")[1:]:
        body, closing, _ = part.partition("<")
        if closing and body and "\n" not in body:
            yield body


# Pieces of a line that are judged again on their own, in verdict order.
SEGMENTS = [
    re.compile(r"(?:\A|(?<=[ \t<]))(?:#+|//|--|;)[ \t]+([^\n]+)").findall,
    re.compile(r"/\*([^\n]*?)(?:\*/|\Z)").findall,
    html_comments,
    html_text,
    re.compile(r"\"([^\"\n]{1,200})\"").findall,
    re.compile(r"'([^'\n]{1,200})'").findall,
]
CODE_SPAN = re.compile(r"(`+)([^`\n]+)\1")

# --- lexers ----------------------------------------------------------------

NAME_START = r"A-Za-z_\u00aa\u00b5\u00ba\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u02af"
NAME_CHAR = NAME_START + r"0-9"
PY_TOKEN = re.compile(
    r"(?P<comment>#[^\n]*)"
    r"|(?P<string>(?:[rR][bBfF]?|[bB][rR]?|[fF][rR]?|[uU])?(?:\"\"\"|'''|\"|'))"
    r"|(?P<name>[" + NAME_START + r"][" + NAME_CHAR + r"]*)"
    r"|(?P<number>[0-9][A-Za-z0-9_.]*)"
    r"|(?P<space>[ \t\r\f\v]+)"
    r"|(?P<punct>[\s\S])")
PY_PLAIN = re.compile(r"[^\\\n{}\"']+")
JS_TOKEN = re.compile(
    r"(?P<comment>//[^\n]*|/\*[\s\S]*?(?:\*/|\Z))"
    r"|(?P<string>'(?:\\[\s\S]|[^'\\\n])*'?|\"(?:\\[\s\S]|[^\"\\\n])*\"?)"
    r"|(?P<template>`)"
    r"|(?P<name>#?[" + NAME_START + r"$][" + NAME_CHAR + r"$]*)"
    r"|(?P<number>\.?[0-9][A-Za-z0-9_.]*)"
    r"|(?P<space>[ \t\r\f\v\u00a0]+)"
    r"|(?P<punct>\+\+|--|=>|\.\.\.|[\s\S])")
JS_PLAIN = re.compile(r"[^\\`$\n]+")
# Bounded, so that a line full of unclosed brackets stays cheap.
JS_REGEX = re.compile(r"/(?:\\[^\n]|\[(?:\\[^\n]|[^\]\\\n]){0,2000}\]|[^\\/\[\n]){1,2000}/[A-Za-z]*")
BEFORE_REGEX = frozenset(
    "return typeof instanceof in of new delete void throw case do else yield await default".split())
JSON_TOKEN = re.compile(
    r"(?P<comment>//[^\n]*|/\*[\s\S]*?(?:\*/|\Z))"
    r"|(?P<string>\"(?:\\[\s\S]|[^\"\\\n])*\"?)"
    r"|(?P<space>[ \t\r\f\v]+)"
    r"|(?P<punct>[\s\S])")
ESCAPE = re.compile(r"\\(u[0-9A-Fa-f]{4}|x[0-9A-Fa-f]{2}|[\s\S])")
ESCAPED_LETTER = re.compile(r"[A-Za-z0-9]")

# --- line based formats ----------------------------------------------------

ITEM = r"\"[^\"\n]*\"|'[^'\n]*'|[^ \t,\[\]\"'#{}]+"
ITEMS = re.compile(ITEM)
SCALARS = re.compile(
    r"[ \t]*(?:\[[ \t]*)?(?:" + ITEM + r")(?:[ \t]*,[ \t]*(?:" + ITEM + r"))*[ \t]*(?:,[ \t]*)?(?:\][ \t]*)?"
    r"(?:#[^\n]*)?\Z")
YAML_KEY = re.compile(
    r"[ \t]*(?:-[ \t]+)*(\"[^\"\n]*\"|'[^'\n]*'|[A-Za-z_$\u00c0-\u00ff][A-Za-z0-9_.$/\-\u00c0-\u00ff]*)"
    r"[ \t]*:(?=[ \t]|\Z)")
YAML_ITEM = re.compile(r"[ \t]*(?:-[ \t]+)+")
TOML_KEY = re.compile(r"[ \t]*(\"[^\"\n]*\"|'[^'\n]*'|[A-Za-z0-9_.\-]+)[ \t]*=")
TOML_TABLE = re.compile(r"[ \t]*\[\[?([^\]\n]+)\]\]?[ \t]*(?:#[^\n]*)?\Z")
ASSIGNMENT = re.compile(
    r"[ \t]*(?:(?:export|local|readonly|declare|typeset|override|ENV|ARG|set)[ \t]+)?"
    r"([A-Za-z_][A-Za-z0-9_]*)[ \t]*(?:[:+?]?=)")
SHELL_FUNCTION = re.compile(
    r"[ \t]*(?:function[ \t]+([A-Za-z_][A-Za-z0-9_:\-]*)|([A-Za-z_][A-Za-z0-9_:\-]*)[ \t]*\(\))")
SHELL_NAMES = [
    re.compile(r"(?:\A|[;&|({])[ \t]*(?:local|readonly|declare|typeset|export|unset)(?:[ \t]+-[A-Za-z]+)*"
               r"[ \t]+([A-Za-z_][A-Za-z0-9_]*)"),
    re.compile(r"(?<![A-Za-z0-9_])for[ \t]+([A-Za-z_][A-Za-z0-9_]*)[ \t]+in(?![A-Za-z0-9_])"),
]
SHELL_READ = re.compile(r"(?<![A-Za-z0-9_\-])read(?:[ \t]+-[A-Za-z]+(?:[ \t]+(?:\"[^\"\n]*\"|'[^'\n]*'))?)*"
                        r"((?:[ \t]+[A-Za-z_][A-Za-z0-9_]*)+)")
MAKE_TARGET = re.compile(r"([^ \t#=:][^#=:\n]*):(?![=:])([^#\n]*)")
DOCKER_FROM = re.compile(r"[ \t]*FROM[ \t]")
DOCKER_STAGE = re.compile(r"(?<![ \t])[ \t]+[Aa][Ss][ \t]+([A-Za-z0-9_.\-]+)")
DOCKER_VARIABLE = re.compile(r"[ \t]*(?:ENV|ARG)[ \t]+([A-Za-z_][A-Za-z0-9_]*)")
POWERSHELL_ASSIGNMENT = re.compile(r"[ \t]*\$([A-Za-z_][A-Za-z0-9_]*)[ \t]*=")

# --- documents -------------------------------------------------------------

FENCE = re.compile(r"[ \t\r\f\v]{0,3}(`{3,}|~{3,})[ \t\r\f\v]*([^ \t\r\f\v]*)")
HEADING = re.compile(r"[ ]{0,3}(#{1,6})[ \t\r\f\v]+")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class Problem(Exception):
    """The gate cannot run: bad option, bad file or no repository."""


@functools.lru_cache(maxsize=None)  # words repeat all over a repository
def fold(word):
    return MARKS.sub("", unicodedata.normalize("NFD", word)).lower()


def has_tilde(text):
    return ANY_MARKED.search(text) is not None and MARKED_IN_WORD.search(text) is not None


def split_words(text):
    words = []
    for run in RUN.findall(text):
        words.extend(fold(part) for part in PART.findall(run))
    return words


def drop_hashes(text):
    return HEX.sub(lambda m: " " if m.group()[1:2] in ("x", "X") or len(ALTERNATION.findall(m.group())) >= 3
                   else m.group(), text)


def looks_random(blob):
    digits = sum(1 for c in blob if "0" <= c <= "9")
    lower = sum(1 for c in blob if "a" <= c <= "z")
    upper = sum(1 for c in blob if "A" <= c <= "Z")
    return digits >= 3 and lower >= 3 and upper >= 3


def unescape(body):
    """Turns string escapes into the text they stand for, keeping line breaks."""
    def decode(match):
        code = match.group(1)
        if len(code) > 1:
            number = int(code[1:], 16)
            return " " if 0xD800 <= number <= 0xDFFF else chr(number)
        if code == "\n":
            return "\n"
        return " " if ESCAPED_LETTER.match(code) else code
    return ESCAPE.sub(decode, body)


def glob_regex(pattern):
    """`**/` any folders, `**` anything, `*` and `?` inside one path segment."""
    out, index = [], 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            out.append("(?:[^/]*/)*")
            index += 3
        elif pattern.startswith("**", index):
            out.append("[^\n]*")
            index += 2
        elif pattern[index] == "*":
            out.append("[^/]*")
            index += 1
        elif pattern[index] == "?":
            out.append("[^/]")
            index += 1
        else:
            out.append(re.escape(pattern[index]))
            index += 1
    return "".join(out) + r"\Z"


class Globs:
    def __init__(self, patterns):
        self.patterns = [re.compile(glob_regex(p)) for p in patterns]

    def match(self, path):
        return any(p.match(path) for p in self.patterns)


class Rules:
    """Shared word data joined with one repository's configuration."""

    def __init__(self, data, config):
        unknown = [k for k in config if not k.startswith("_") and k not in CONFIG_KEYS]
        if unknown:
            raise Problem("unknown configuration keys: " + ", ".join(unknown))
        defaults = data["defaults"]
        self.strong = frozenset(data["strong"])
        self.names_only = frozenset(data["names_only"])
        self.weak = frozenset(data["weak"])
        # Endings that English hardly uses, so an unlisted word is still caught.
        self.endings = tuple(data["suffixes"]["endings"])
        self.ending_minimum = data["suffixes"]["minimum_length"]
        self.ending_exceptions = frozenset(data["suffixes"]["exceptions"]) | self.names_only | self.weak
        # A word glued to an acronym without a hump: ID or API, then lower case.
        self.after_acronym = re.compile(r"(?<![A-Z])(?:%s)([a-z]{4,})" % "|".join(data["acronyms"]))
        self.connectors = data["connectors"]
        self.terms = data["allowed_terms"] + config.get("allowed_terms", [])
        self.allowed_names = frozenset(data.get("allowed_names", []) + config.get("allowed_names", []))
        self.allowed_strings = frozenset(config.get("allowed_strings", []))
        self.allowed_lines = [(Globs([entry["files"]]), re.compile(entry["pattern"]))
                              for entry in config.get("allowed_lines", [])]
        self.vendored = Globs(config.get("vendored", []))
        self.vendored_except = Globs(config.get("vendored_except", []))
        self.exempt = Globs(config.get("exempt", []))
        self.legacy_files = Globs(config.get("legacy_files", []))
        self.translated = Globs(defaults["translated"])
        self.default_content_exempt = Globs(defaults["content_exempt"])
        self.content_checked = Globs(defaults["content_checked"])
        self.content_exempt = Globs(config.get("content_exempt", []))
        self.parity_exempt = Globs(defaults["parity_exempt"] + config.get("parity_exempt", []))
        self.obsolete_english = Globs(defaults["obsolete_english"])
        self.wrong_suffix = Globs(defaults["wrong_suffix"])
        self.layout = config.get("layout", []) + [{"source": "**", "translation": "{dir}{name}.{lang}{ext}"}]
        self.layout_globs = [Globs([rule["source"]]) for rule in self.layout]
        self.legacy_exact = set()
        self.legacy_wildcards = []
        for name in config.get("legacy_names", []):
            self.add_legacy_name(name)
        self.name_cache = {}
        self.text_cache = {}

    def add_legacy_name(self, name):
        if "*" in name:
            self.legacy_wildcards.append(re.compile("[^\n]*".join(re.escape(p) for p in name.split("*")) + r"\Z"))
        else:
            self.legacy_exact.add(name)

    def is_legacy_name(self, span):
        if span in self.legacy_exact or span.lstrip("/") in self.legacy_exact:
            return True
        return any(p.match(span) for p in self.legacy_wildcards)

    def not_read(self, path):
        """Named, but the content is not judged: catalogs, licences, lock files."""
        if self.content_exempt.match(path):
            return True
        return self.default_content_exempt.match(path) and not self.content_checked.match(path)

    def skipped(self, path):
        """Not read and not named: third party, legacy and vendored files."""
        if self.vendored.match(path) and not self.vendored_except.match(path):
            return True
        return self.exempt.match(path) or self.legacy_files.match(path)

    # -- verdicts

    def drop_terms(self, text):
        for term in self.terms:
            text = text.replace(term, " ")
        return text

    def clean(self, line):
        for pattern in NOISE:
            line = pattern.sub(" ", line)
        line = BLOB.sub(lambda m: " " if looks_random(m.group()) else m.group(), line)
        return self.drop_terms(drop_hashes(line))

    def is_strong(self, word):
        if word in self.strong:
            return True
        return (len(word) >= self.ending_minimum and word.endswith(self.endings)
                and word not in self.ending_exceptions)

    def name_reason(self, name, flag=False, mentioned=False):
        """mentioned: the name is only written about, in a comment or a text."""
        key = (name, flag, mentioned)
        if key not in self.name_cache:
            self.name_cache[key] = self.judge_name(name, flag, mentioned)
        return self.name_cache[key]

    def judge_name(self, name, flag, mentioned):
        if name in self.allowed_names or name in self.allowed_strings:
            return None
        text = drop_hashes(self.drop_terms(name))
        if has_tilde(text):
            return "accented letter"
        # A mention needs a word that is Portuguese for sure: COR_GC_STAT and
        # Win32_System_Com are quoted in English text all the time.
        found = set(w for w in split_words(text) if self.is_strong(w) or (w in self.names_only and not mentioned))
        found.update(w for w in self.after_acronym.findall(text) if w in self.strong)
        if found:
            return " ".join(sorted(found))
        return None if mentioned and not flag else self.connector_reason(text, flag)

    def connector_reason(self, name, flag):
        for chunk in name.split("."):
            words = split_words(chunk)
            count = len(words)
            if count < 2 or len(ALTERNATION.findall(chunk)) >= 3:
                continue
            shouting = chunk == chunk.upper()
            for index, word in enumerate(words):
                rule = self.connectors.get(word)
                if rule is None:
                    continue
                if rule["where"] == "middle":
                    fits = 0 < index < count - 1
                elif rule["where"] == "not_last":
                    fits = index < count - 1
                else:
                    fits = index > 0
                if not fits and not (index == 0 and shouting and rule.get("leading_when_upper")):
                    continue
                previous = words[index - 1] if index else ""
                following = words[index + 1] if index + 1 < count else ""
                if len(previous) == 1 or len(following) == 1:
                    continue
                if previous in rule.get("skip_if_previous", []) or following in rule.get("skip_if_next", []):
                    continue
                leading = index == 0 or previous in rule.get("leading_after", [])
                # A command line flag is never a semaphore or a COM library.
                if leading and not flag and following in rule.get("skip_if_next_when_leading", []):
                    continue
                # "users do not" is English; "status_do_gateway" and "class_do_x" are not plurals.
                if (rule.get("skip_if_previous_is_plural") and previous.endswith("s") and not previous.endswith("ss")
                        and previous not in rule.get("singular", [])):
                    continue
                return "joined by " + word
        return None

    def text_reason(self, line):
        # Lines and quoted pieces repeat, and most cannot hold Portuguese: skip the cleaning for those.
        if line not in self.text_cache:
            self.text_cache[line] = self.judge_text(line) if self.may_hold_portuguese(line) else None
        return self.text_cache[line]

    def judge_text(self, line):
        text = self.clean(line)
        if has_tilde(text):
            return "accented letter"
        words = split_words(text)
        strong = set(w for w in words if self.is_strong(w))
        if not strong:
            return None
        listed = strong | set(w for w in words if w in self.names_only or w in self.weak)
        if len(listed) >= 2:
            return " ".join(sorted(listed))
        if ACCENT.search(text):
            return " ".join(sorted(strong)) + " on an accented line"
        # A lone word: the holes of a message, such as %s or {}, do not count as words.
        bare = PLACEHOLDER.sub(" ", text)
        words = split_words(bare)
        if (words and words[0] in strong
                and (len(words) == 1 or (len(words) == 2 and words[0].endswith(INFINITIVE)))):
            if " ".join(RUN.findall(bare)) in self.allowed_strings:
                return None
            return words[0] + " alone"
        return None

    def may_hold_portuguese(self, line):
        """Cheap test: without a sure word, a tilde or an acronym, no piece of a line can fail."""
        # An allowed term glued to a word changes how it splits, and noise removal (an e-mail address,
        # say) can eat into a term first, so look at the line both ways.
        bare = self.drop_terms(line)
        return (has_tilde(line) or self.after_acronym.search(bare) is not None
                or any(self.is_strong(word) for word in split_words(line))
                or (bare != line and any(self.is_strong(word) for word in split_words(bare))))

    def segment_reason(self, line):
        """The first piece of a line that is Portuguese by itself."""
        parts = [part for extract in SEGMENTS for part in extract(line)]
        if line.lstrip(" \t").startswith("|"):
            parts.extend(line.split("|"))
        for part in parts:
            reason = self.text_reason(part)
            if reason:
                return reason
        return None

    def identifier_reason(self, value):
        flag = value.startswith("-")
        bare = value.lstrip("-") if flag else value
        if len(value) > 100 or not IDENTIFIER_LIKE.match(bare) or value in self.allowed_strings:
            return None
        if ADDRESS.match(bare):
            return None
        return self.name_reason(bare.lstrip("#."), flag)

    def code_reason(self, token):
        """A word of a comment or document written the way code is: (name, reason)."""
        token = TRAILING.sub("", token).lstrip(":!?$")
        flag = token.startswith("--")
        bare = token.lstrip("-") if flag else token
        if not IDENTIFIER_LIKE.match(bare) or HEX_COLOR.match(bare) or token in self.allowed_strings:
            return token, None
        if flag or CODE_LIKE.search(bare) or "-" in bare:
            return token, self.name_reason(bare.lstrip("#."), flag, True)
        return token, None

    def path_reason(self, token):
        # An address is not part of the path: git@github.com:owner/repo.
        token = EMAIL.sub("", TRAILING.sub("", token.split("#", 1)[0]))
        token = BLOB.sub(lambda m: "" if looks_random(m.group()) else m.group(), token)
        if "/" not in token and not EXTENSION.search(token):
            return None
        for segment in token.split("/"):
            reason = self.name_reason(EXTENSION.sub("", segment))
            if reason:
                return reason
        return None


# --- lexing ----------------------------------------------------------------
# A token is (kind, value, line, inner tokens of an interpolated string).

def lex_python(source, pos, line, field):
    tokens, depth, size = [], 0, len(source)
    while pos < size:
        match = PY_TOKEN.match(source, pos)
        kind, value = match.lastgroup, match.group()
        if kind == "string":
            token, pos, line = python_string(source, match.end(), line, value)
            tokens.append(token)
            continue
        if kind == "punct":
            if value == "\n":
                line += 1
                pos += 1
                continue
            if field:
                if value in ("(", "[", "{"):
                    depth += 1
                elif value in (")", "]", "}"):
                    if depth == 0:
                        return tokens, pos, line
                    depth -= 1
                elif depth == 0 and (value == ":" or (value == "!" and source[pos + 1:pos + 2] != "=")):
                    return tokens, pos, line
        if kind in ("comment", "name", "punct"):
            tokens.append((kind, value, line, None))
        pos = match.end()
    return tokens, pos, line


def python_field(source, pos, line):
    tokens, pos, line = lex_python(source, pos, line, True)
    if source[pos:pos + 1] == "}":
        return tokens, pos + 1, line
    size = len(source)
    while pos < size:  # conversion and format spec
        char = source[pos]
        if char == "{":
            found, pos, line = python_field(source, pos + 1, line)
            tokens.extend(found)
            continue
        pos += 1
        if char == "}":
            break
        if char == "\n":
            line += 1
    return tokens, pos, line


def python_string(source, pos, line, opener):
    quote = opener.lstrip("rRbBuUfF")
    interpolated = "f" in opener[:len(opener) - len(quote)].lower()
    start, body, inner, size = line, [], [], len(source)
    while pos < size:
        plain = PY_PLAIN.match(source, pos)
        if plain:
            body.append(plain.group())
            pos = plain.end()
            continue
        if source.startswith(quote, pos):
            pos += len(quote)
            break
        char = source[pos]
        if char == "\\":
            pair = source[pos:pos + 2]
            body.append(pair)
            line += pair.count("\n")
            pos += 2
            continue
        if char == "\n":
            if len(quote) == 1:
                break
            line += 1
        elif interpolated and char in ("{", "}") and source[pos + 1:pos + 2] == char:
            body.append(char)
            pos += 2
            continue
        elif interpolated and char == "{":
            found, pos, end = python_field(source, pos + 1, line)
            inner.extend(found)
            body.append("\x00" + "\n" * (end - line))
            line = end
            continue
        body.append(char)
        pos += 1
    return ("string", "".join(body), start, inner), pos, line


def regex_follows(previous, before):
    if previous is None:
        return True
    if previous[0] == "name":
        return previous[1] in BEFORE_REGEX and not (before is not None and before[1] == ".")
    if previous[0] == "punct":
        return previous[1] not in (")", "]", "++", "--")
    return False


def lex_javascript(source, pos, line, field):
    tokens, depth, size = [], 0, len(source)
    previous = before = None
    if pos == 0 and source.startswith("#!"):
        end = source.find("\n")
        pos = size if end < 0 else end
        tokens.append(("comment", source[:pos], 1, None))
    while pos < size:
        match = JS_TOKEN.match(source, pos)
        kind, value, end = match.lastgroup, match.group(), match.end()
        if kind == "punct" and value == "\n":
            line += 1
            pos = end
            continue
        if kind == "space":
            pos = end
            continue
        if kind == "comment":
            tokens.append(("comment", value, line, None))
            line += value.count("\n")
            pos = end
            continue
        if kind == "punct" and value == "/" and regex_follows(previous, before):
            regex = JS_REGEX.match(source, pos)
            if regex:
                found = regex.group()
                token = ("regex", found[1:found.rfind("/")], line, None)
                tokens.append(token)
                before, previous = previous, token
                pos = regex.end()
                continue
        if kind == "template":
            token, pos, line = javascript_template(source, end, line)
            tokens.append(token)
            before, previous = previous, token
            continue
        if kind == "string":
            closed = len(value) > 1 and value.endswith(value[0])
            token = ("string", value[1:-1] if closed else value[1:], line, [])
            line += value.count("\n")
        else:
            if kind == "punct" and field:
                if value in ("(", "[", "{"):
                    depth += 1
                elif value in (")", "]", "}"):
                    if depth == 0:
                        return tokens, pos, line
                    depth -= 1
            token = (kind, value, line, None)
        if kind != "number":
            tokens.append(token)
        before, previous = previous, token
        pos = end
    return tokens, pos, line


def javascript_template(source, pos, line):
    start, body, inner, size = line, [], [], len(source)
    while pos < size:
        plain = JS_PLAIN.match(source, pos)
        if plain:
            body.append(plain.group())
            pos = plain.end()
            continue
        char = source[pos]
        if char == "`":
            pos += 1
            break
        if char == "\\":
            pair = source[pos:pos + 2]
            body.append(pair)
            line += pair.count("\n")
            pos += 2
            continue
        if source.startswith("${", pos):
            found, pos, end = lex_javascript(source, pos + 2, line, True)
            inner.extend(found)
            body.append("\x00" + "\n" * (end - line))
            line = end
            pos += 1
            continue
        if char == "\n":
            line += 1
        body.append(char)
        pos += 1
    return ("string", "".join(body), start, inner), pos, line


def lex_json(source):
    tokens, pos, line, size = [], 0, 1, len(source)
    while pos < size:
        match = JSON_TOKEN.match(source, pos)
        kind, value = match.lastgroup, match.group()
        pos = match.end()
        if value == "\n":
            line += 1
        elif kind == "string":
            closed = len(value) > 1 and value.endswith('"')
            tokens.append(("string", value[1:-1] if closed else value[1:], line, []))
        elif kind == "comment":
            tokens.append(("comment", value, line, None))
            line += value.count("\n")
        elif kind == "punct":
            tokens.append(("punct", value, line, None))
    return tokens


# --- events ----------------------------------------------------------------
# An event is (kind, line, value):
#   name     an identifier or key
#   prose    one line of a comment, string or document
#   literal  the whole value of a string, which may be an id or a path

def translation_values(tokens, language):
    """Indexes of the tokens under a `pt` or `es` key: translation tables."""
    solid = [i for i, t in enumerate(tokens) if t[0] != "comment"]
    skip, k = set(), 0
    while k < len(solid):
        token = tokens[solid[k]]
        may_be_key = token[0] == "string" or (language == "javascript" and token[0] == "name")
        if (may_be_key and token[1] in ("pt", "es", "pt-BR") and 0 < k < len(solid) - 1
                and tokens[solid[k - 1]][:2] in (("punct", "{"), ("punct", ","))
                and tokens[solid[k + 1]][:2] == ("punct", ":")):
            depth, j = 0, k + 2
            while j < len(solid):
                kind, value = tokens[solid[j]][:2]
                if kind == "punct":
                    if value in ("(", "[", "{"):
                        depth += 1
                    elif value in (")", "]", "}"):
                        if depth == 0:
                            break
                        depth -= 1
                    elif value in (",", ";") and depth == 0:
                        break
                skip.add(solid[j])
                j += 1
            k = j
            continue
        k += 1
    return skip


def interpolation_names(tokens, events):
    """Code between the braces of a translated string is still code."""
    for kind, value, line, inner in tokens:
        if kind == "name":
            events.append(("name", line, value))
        elif inner:
            interpolation_names(inner, events)


def token_events(tokens, language, events):
    skip = translation_values(tokens, language)
    for index, (kind, value, line, inner) in enumerate(tokens):
        if kind == "comment":
            for offset, part in enumerate(value.split("\n")):
                events.append(("prose", line + offset, part))
        elif index in skip:
            interpolation_names(inner or [], events)
        elif kind == "name":
            events.append(("name", line, value))
        elif kind in ("string", "regex"):
            body = unescape(value)
            for offset, part in enumerate(body.split("\n")):
                events.append(("prose", line + offset, part))
            if kind == "regex":
                continue
            following = index + 1
            while following < len(tokens) and tokens[following][0] == "comment":
                following += 1
            if language == "json" and following < len(tokens) and tokens[following][:2] == ("punct", ":"):
                events.append(("name", line, body))
            else:
                events.append(("literal", line, body))
            token_events(inner, language, events)


def unquote(text):
    if len(text) > 1 and text[0] in ("\"", "'") and text[-1] == text[0]:
        return text[1:-1]
    return text


def value_events(number, rest, events):
    """A scalar or a flat list after a key: each item may be an id or a path."""
    if SCALARS.match(rest):
        for item in ITEMS.findall(rest.split(" #", 1)[0]):
            events.append(("literal", number, unquote(item)))


def line_events(kind, number, line, events):
    events.append(("prose", number, line))
    if kind == "yaml":
        key = YAML_KEY.match(line)
        if key:
            events.append(("name", number, unquote(key.group(1))))
            value_events(number, line[key.end():], events)
        else:
            item = YAML_ITEM.match(line)
            if item:
                value_events(number, line[item.end():], events)
    elif kind == "toml":
        table = TOML_TABLE.match(line)
        key = TOML_KEY.match(line)
        if table:
            events.append(("name", number, table.group(1).strip(" \t")))
        elif key:
            events.append(("name", number, unquote(key.group(1))))
            value_events(number, line[key.end():], events)
    elif kind in ("shell", "env", "make", "docker"):
        assignment = ASSIGNMENT.match(line)
        if assignment:
            events.append(("name", number, assignment.group(1)))
            value_events(number, line[assignment.end():], events)
        for pattern in SHELL_NAMES:
            events.extend(("name", number, name) for name in pattern.findall(line))
        for names in SHELL_READ.findall(line):
            events.extend(("name", number, name) for name in SPACES.split(names) if name)
        if kind == "shell":
            function = SHELL_FUNCTION.match(line)
            if function:
                events.append(("name", number, function.group(1) or function.group(2)))
        elif kind == "make" and not assignment:
            target = MAKE_TARGET.match(line)
            if target:
                names = SPACES.split(target.group(1))
                if names[0] == ".PHONY":
                    names += SPACES.split(target.group(2))
                events.extend(("name", number, name) for name in names if name)
        elif kind == "docker":
            stage = DOCKER_FROM.match(line) and DOCKER_STAGE.search(line)
            for found in (stage, DOCKER_VARIABLE.match(line)):
                if found:
                    events.append(("name", number, found.group(1)))
    elif kind == "powershell":
        assignment = POWERSHELL_ASSIGNMENT.match(line)
        if assignment:
            events.append(("name", number, assignment.group(1)))


def file_kind(path, text):
    name = path.rsplit("/", 1)[-1].lower()
    if name.endswith(".template"):
        name = name[:-len(".template")]
    if name.endswith((".md", ".mdc", ".markdown")):
        return "markdown"
    if name.endswith((".py", ".pyi")):
        return "python"
    if name.endswith((".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx")):
        return "javascript"
    if name.endswith((".json", ".jsonc", ".json5")):
        return "json"
    if name.endswith((".yml", ".yaml")):
        return "yaml"
    if name.endswith(".toml"):
        return "toml"
    if name in ("makefile", "gnumakefile") or name.endswith(".mk"):
        return "make"
    if name == "dockerfile" or name.startswith("dockerfile."):
        return "docker"
    if name.endswith((".sh", ".bash", ".zsh")):
        return "shell"
    if name.endswith(".ps1"):
        return "powershell"
    if (name.startswith(".env") or ".env." in name or name.endswith((".env", ".conf", ".ini", ".cfg"))
            or name in (".npmrc", ".editorconfig", "env.example")):
        return "env"
    if text.startswith("#!"):
        first = text.split("\n", 1)[0]
        if "python" in first:
            return "python"
        if "node" in first:
            return "javascript"
        if "sh" in first:
            return "shell"
    return "text"


def file_events(kind, text):
    events = []
    if kind == "python":
        token_events(lex_python(text, 0, 1, False)[0], kind, events)
    elif kind == "javascript":
        token_events(lex_javascript(text, 0, 1, False)[0], kind, events)
    elif kind == "json":
        token_events(lex_json(text), kind, events)
    else:
        lines = text.split("\n")
        first = 0
        if kind == "markdown":
            if lines[0] == "---" and "---" in lines[1:]:
                first = lines.index("---", 1) + 1
                for number in range(1, first - 1):
                    line_events("yaml", number + 1, lines[number], events)
            for index in range(first, len(lines)):
                line = lines[index]
                if "English" in line and "Espa\u00f1ol" in line and "](" in line:
                    continue  # the language switcher
                events.append(("prose", index + 1, line))
        else:
            for index, line in enumerate(lines):
                line_events(kind, index + 1, line, events)
    return events


# --- checks ----------------------------------------------------------------

def check_content(rules, path, kind, text):
    """Findings of one file as (line, rule, reason, snippet)."""
    exempt = set()
    allowed = [pattern for files, pattern in rules.allowed_lines if files.match(path)]
    lines = text.split("\n")
    for number, line in enumerate(lines, 1):
        mark = COMMENT_MARK.search(line)
        if mark and PRAGMA.search(line, mark.end()):
            exempt.update((number, number + 1))
        if any(pattern.search(line) for pattern in allowed):
            exempt.add(number)
    prose, hard, soft, pieces = {}, {}, {}, {}

    def note(table, number, value, reason):
        if reason and (number, value) not in table:
            table[(number, value)] = reason

    for event, number, value in file_events(kind, text):
        if number in exempt:
            continue
        if event == "name":
            note(hard, number, value, rules.name_reason(value))
        elif event == "literal":
            if SPACES.search(value):
                continue
            note(soft, number, value, rules.identifier_reason(value) or rules.path_reason(value))
        else:
            spans = []

            def keep(match, spans=spans):
                content = match.group(2).strip(" \t")
                if rules.is_legacy_name(content):
                    return " "
                spans.append(content)
                return match.group()

            line = CODE_SPAN.sub(keep, value)
            reason = rules.text_reason(line)
            if reason:
                prose.setdefault(number, reason)
            else:
                suspect = rules.may_hold_portuguese(line)
                reason = suspect and rules.segment_reason(line)
                if reason:
                    pieces.setdefault(number, reason)
                for span in spans:
                    note(soft, number, span, rules.identifier_reason(span))
                cleaned = rules.clean(line)
                for token in TOKEN.findall(cleaned):
                    note(soft, number, token, rules.path_reason(token))
                    # A command line flag can fail by a connector alone.
                    if suspect or "--" in token:
                        name, found_in_name = rules.code_reason(token)
                        note(soft, number, name, found_in_name)
                for pattern in (REFERENCES if suspect else ()):
                    for name in pattern.findall(cleaned):
                        note(soft, number, name, rules.name_reason(name, False, True))
            for match in ATTRIBUTE.finditer(line):
                for item in SPACES.split(match.group(1) or match.group(2) or ""):
                    if item:
                        note(soft, number, item, rules.name_reason(item))

    # A piece of a line matters only when nothing else reported the line.
    reported = set(number for number, _ in hard) | set(number for number, _ in soft)
    for number, reason in pieces.items():
        if number not in reported:
            prose.setdefault(number, reason)

    found = [(number, "text", reason, lines[number - 1]) for number, reason in prose.items()]
    found += [(number, "name", reason, value) for (number, value), reason in hard.items()]
    found += [(number, "name", reason, value) for (number, value), reason in soft.items()
              if number not in prose and (number, value) not in hard]
    return found


def check_paths(rules, files):
    found, seen = [], set()
    for path in files:
        if rules.skipped(path) or rules.translated.match(path):
            continue
        segments = path.split("/")
        for index, segment in enumerate(segments):
            last = index == len(segments) - 1
            prefix = "/".join(segments[:index + 1]) + ("" if last else "/")
            if prefix in seen:
                continue
            seen.add(prefix)
            reason = rules.name_reason(LAST_SUFFIX.sub("", segment) if last else segment)
            if reason:
                found.append((prefix, 1, "path", reason, segment))
    return found


def translation_path(rules, path, language):
    for rule, globs in zip(rules.layout, rules.layout_globs):
        if globs.match(path):
            star = rule["source"].find("*")
            prefix = rule["source"][:star if star >= 0 else 0]
            prefix = prefix[:prefix.rfind("/") + 1]
            folder = path[:path.rfind("/") + 1]
            base = path[len(folder):]
            dot = base.rfind(".")
            target = rule["translation"]
            for key, value in (("{lang}", language), ("{dir}", folder), ("{name}", base[:dot]),
                               ("{ext}", base[dot:]), ("{rest}", path[len(prefix):])):
                target = target.replace(key, value)
            return target
    raise Problem("no translation layout for " + path)


def outline(text):
    """Heading levels and code fence languages in document order, with lines."""
    items, fence = [], None
    for number, line in enumerate(text.split("\n"), 1):
        marker = FENCE.match(line)
        if marker:
            if fence is None:
                fence = marker.group(1)
                items.append(("code:" + marker.group(2), number))
            elif marker.group(1)[0] == fence[0] and len(marker.group(1)) >= len(fence):
                fence = None
            continue
        if fence is None:
            heading = HEADING.match(line)
            if heading:
                items.append(("h%d" % len(heading.group(1)), number))
    return items


def structure_difference(source, translation):
    expected, actual = outline(source), outline(translation)
    for index in range(max(len(expected), len(actual))):
        want = expected[index][0] if index < len(expected) else "end"
        have = actual[index][0] if index < len(actual) else "end"
        if want != have:
            line = actual[index][1] if index < len(actual) else translation.rstrip("\n").count("\n") + 1
            return line, "item %d is %s, the source has %s" % (index + 1, have, want)
    return None


def check_parity(rules, repository, files, selected):
    documents = [p for p in files
                 if p.lower().endswith((".md", ".mdc")) and not rules.skipped(p)
                 and not repository.is_link(p)]
    listed = set(files)
    translated = set(p for p in documents if rules.translated.match(p))
    expected, found = set(), []
    for path in documents:
        if path in translated or rules.obsolete_english.match(path) or rules.wrong_suffix.match(path):
            continue
        for language in LANGUAGES:
            target = translation_path(rules, path, language)
            expected.add(target)
            if rules.parity_exempt.match(path) or not selected(path):
                continue
            if target not in listed:
                found.append((path, 1, "parity", "no %s translation, expected %s" % (language, target), ""))
            elif not (repository.text(target) or "").strip(" \t\n") and (repository.text(path) or "").strip(" \t\n"):
                found.append((target, 1, "parity", "empty translation of %s" % path, ""))
            elif repository.data(path) == repository.data(target):
                found.append((target, 1, "parity", "identical to %s, so not translated" % path, ""))
            else:
                difference = structure_difference(repository.text(path) or "", repository.text(target) or "")
                if difference:
                    found.append((target, difference[0], "parity",
                                  "structure differs from %s: %s" % (path, difference[1]), ""))
    for path in documents:
        if rules.parity_exempt.match(path) or not selected(path):
            continue
        if rules.obsolete_english.match(path):
            found.append((path, 1, "parity", "obsolete English copy, English belongs in the unsuffixed file", ""))
        elif rules.wrong_suffix.match(path):
            found.append((path, 1, "parity", "wrong language suffix, use pt-BR or es", ""))
        elif path in translated and path not in expected:
            found.append((path, 1, "parity", "translation without a source", ""))
    return found


# --- repository ------------------------------------------------------------

def git(root, *arguments):
    environment = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
    try:
        result = subprocess.run(["git", "-C", root] + list(arguments), capture_output=True, env=environment)
    except OSError as error:
        raise Problem("cannot run git: %s" % error.strerror)
    if result.returncode != 0:
        raise Problem("git %s failed: %s" % (arguments[0], result.stderr.decode("utf-8", "replace").strip()))
    return result.stdout.decode("utf-8", "replace")


class Repository:
    """Tracked files plus untracked files that are not ignored."""

    def __init__(self, start):
        if not os.path.isdir(start):
            raise Problem("not a folder: " + start)
        self.root = git(start, "rev-parse", "--show-toplevel").rstrip("\r\n")
        listing = git(self.root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
        self.real = {}
        for name in listing.split("\0"):
            if not name:
                continue
            full = os.path.join(self.root, name)
            if os.path.islink(full) or os.path.isfile(full):
                self.real[unicodedata.normalize("NFC", name)] = full
        self.files = sorted(self.real)

    def is_link(self, path):
        return os.path.islink(self.real[path])

    def data(self, path):
        try:
            with open(self.real[path], "rb") as handle:
                return handle.read()
        except OSError as error:
            raise Problem("cannot read %s: %s" % (path, error.strerror))

    def text(self, path):
        """Decoded content, or None for a binary file."""
        data = self.data(path)
        if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
            text = data.decode("utf-16", "replace")
        elif b"\0" in data[:8000]:
            return None
        else:
            text = data.decode("utf-8-sig", "replace")
        return unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n"))


def load_legacy_names(rules, repository):
    """Strings written in legacy modules may be quoted in code spans."""
    for path in repository.files:
        if not rules.legacy_files.match(path) or repository.is_link(path):
            continue
        text = repository.text(path)
        if text is None:
            continue
        kind = file_kind(path, text)
        if kind not in ("python", "javascript", "json"):
            continue
        for event, _, value in file_events(kind, text):
            if event in ("literal", "name") and value and not SPACES.search(value):
                if rules.name_reason(value):
                    rules.add_legacy_name(value)
                    for segment in value.split("/"):
                        if segment and rules.name_reason(segment):
                            rules.add_legacy_name(segment)


def check(repository, rules, groups, selected):
    """All findings as (path, line, rule, reason, snippet), sorted."""
    load_legacy_names(rules, repository)
    found = []
    if "paths" in groups:
        found += [f for f in check_paths(rules, repository.files) if selected(f[0])]
    if "code" in groups or "docs" in groups:
        for path in repository.files:
            if (not selected(path) or rules.skipped(path) or rules.translated.match(path)
                    or rules.not_read(path) or repository.is_link(path)):
                continue
            text = repository.text(path)
            if text is None:
                continue
            kind = file_kind(path, text)
            if ("docs" if kind == "markdown" else "code") not in groups:
                continue
            found += [(path, number, rule, reason, value)
                      for number, rule, reason, value in check_content(rules, path, kind, text)]
    if "parity" in groups:
        found += check_parity(rules, repository, repository.files, selected)
    cleaned = []
    for path, number, rule, reason, value in found:
        value = CONTROL.sub(" ", value.replace("\x00", "{}")).strip(" ")[:120]
        cleaned.append((path, number, RULES.index(rule), reason, value))
    return [(path, number, RULES[rule], reason, value)
            for path, number, rule, reason, value in sorted(cleaned)]


# --- command line ----------------------------------------------------------

def load_json(path, what):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except OSError as error:
        raise Problem("cannot read the %s %s: %s" % (what, path, error.strerror))
    except ValueError:
        raise Problem("the %s %s is not valid JSON" % (what, path))


def parse(arguments):
    parser = argparse.ArgumentParser(prog="check-language", allow_abbrev=False, description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("root", nargs="?", default=".", help="any folder of the repository")
    parser.add_argument("--config", help="per repository configuration (default: next to this program)")
    parser.add_argument("--words", help="shared word list (default: next to this program)")
    parser.add_argument("--rules", default=",".join(GROUPS), help="any of paths,code,docs,parity")
    parser.add_argument("--only", action="append", default=[], help="report only these paths (glob)")
    parser.add_argument("--exclude", action="append", default=[], help="skip these paths (glob)")
    parser.add_argument("--summary", action="store_true", help="print counts only")
    parser.add_argument("--max", type=int, default=0, help="print at most N findings")
    return parser.parse_args(arguments)


def run(arguments):
    options = parse(arguments)
    here = os.path.dirname(os.path.abspath(__file__))
    groups = [g for g in options.rules.split(",") if g]
    if not groups or any(g not in GROUPS for g in groups):
        raise Problem("--rules takes any of " + ",".join(GROUPS))
    data = load_json(options.words or os.path.join(here, "language-words.json"), "word list")
    config_path = options.config or os.path.join(here, "language-config.json")
    config = load_json(config_path, "configuration") if options.config or os.path.exists(config_path) else {}
    rules = Rules(data, config)
    repository = Repository(options.root)
    only, exclude = Globs(options.only), Globs(options.exclude)

    def selected(path):
        return (not options.only or only.match(path)) and not exclude.match(path)

    found = check(repository, rules, groups, selected)
    counts = [(rule, sum(1 for f in found if f[2] == rule)) for rule in RULES]
    files = len(set(f[0] for f in found))
    out = []
    if options.summary:
        out += ["%s %d" % pair for pair in counts]
        out.append("total %d in %d files" % (len(found), files))
    else:
        shown = found[:options.max] if options.max > 0 else found
        for path, number, rule, reason, value in shown:
            out.append("%s:%d: [%s] %s%s" % (path, number, rule, reason, ": " + value if value else ""))
    if out:
        sys.stdout.write("\n".join(out) + "\n")
        sys.stdout.flush()
    if not options.summary:
        if found:
            detail = ", ".join("%s %d" % pair for pair in counts)
            sys.stderr.write("check-language: %d findings in %d files (%s)\n" % (len(found), files, detail))
        else:
            sys.stderr.write("check-language: clean\n")
    return 1 if found else 0


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace", newline="\n")
    try:
        return run(sys.argv[1:])
    except Problem as problem:
        sys.stderr.write("check-language: %s\n" % problem)
        return 2
    except BrokenPipeError:
        with open(os.devnull, "wb") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
        return 1


if __name__ == "__main__":
    sys.exit(main())
