"""Nenhuma chave de tradução pode chegar crua à tela.

`translate()` devolve a própria chave quando não encontra o texto. O efeito é
silencioso: nada quebra, nenhum teste falha, e o operador lê `egress.title` no
lugar de "Saída de rede" — foi exatamente o que aconteceu aqui, cinco vezes no
mesmo painel, até alguém abrir a tela e reparar.

A guarda cobre as chaves escritas literalmente. As montadas em tempo de execução
(`translate(f"health.{status}")`) ficam de fora de propósito: varrê-las por
regex acusaria como órfãs as nove `health.*` que existem e são usadas, e uma
guarda que mente perde a autoridade de reprovar.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCE_DIR = ROOT / "src" / "litellm_rtksync"
CATALOG = SOURCE_DIR / "i18n.py"

LOCALES = SOURCE_DIR / "locales"

# translate("chave.literal", ...) — só o primeiro argumento, e só quando é
# string literal. f-strings e variáveis não casam, que é o que se quer.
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
            "estas chaves chegariam cruas à tela:\n  "
            + "\n  ".join(f"{k}  (usada em {location})" for k, location in sorted(orphans.items())),
        )

    def test_the_three_languages_declare_the_same_set(self):
        """Faltar num idioma é o mesmo defeito, visível só para quem usa aquele idioma."""
        if LOCALES.is_dir():
            sets = []
            for lang in ("en", "pt", "es"):
                catalog_file = LOCALES / f"{lang}.json"
                self.assertTrue(catalog_file.is_file(), f"falta catálogo {lang}.json")
                sets.append(set(DECLARATION.findall(catalog_file.read_text(encoding="utf-8"))))
        else:
            text = CATALOG.read_text(encoding="utf-8")
            # Cada bloco de idioma começa numa linha do tipo `"en": {`
            blocks = re.split(r'^\s*"(?:en|pt|es)"\s*:\s*\{', text, flags=re.M)[1:]
            self.assertEqual(len(blocks), 3, "esperava três blocos de idioma no catálogo")
            sets = [set(DECLARATION.findall(b)) for b in blocks]
        for i, other in enumerate(sets[1:], start=1):
            missing_vars = sets[0] - other
            extra_vars = other - sets[0]
            self.assertEqual(missing_vars, set(), f"bloco {i} não declara: {sorted(missing_vars)}")
            self.assertEqual(extra_vars, set(), f"bloco {i} declara a mais: {sorted(extra_vars)}")


if __name__ == "__main__":
    unittest.main()
