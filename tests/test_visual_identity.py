"""Contrato de identidade visual: mesma casca nos três painéis, paleta própria.

A regra do produto é uma só -- "os frontends devem ter os mesmos componentes,
mas as cores mudam". Isso só se sustenta se a diferença entre os painéis estiver
inteiramente nos VALORES de um conjunto fechado de tokens, e nunca na existência
deles: um token a mais num painel é um componente que só ele sabe desenhar, e a
simetria acaba ali.

Desde o cânone, os valores não moram mais em `render.py`: moram em
`identity.py`, o único arquivo do pacote que pode divergir dos irmãos. Este
teste passou a ler de lá, e é por isso que ele mesmo é IDÊNTICO nos três
repositórios — se o contrato fosse diferente em algum deles, este arquivo
precisaria ser diferente, e `tests/test_siblings_identical.py` reprovaria.

Esta guarda existe porque a alternativa é alguém abrir as três telas lado a lado
e reparar. Isso funcionou até parar de funcionar.
"""

import importlib
import importlib.util
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent

# O pacote é o único diretório sob src/ que declara identidade. Descobri-lo em
# vez de escrever o nome é o que permite este arquivo ser o mesmo nos três.
PACKAGE_DIR = next(
    p for p in sorted((ROOT / "src").iterdir()) if (p / "identity.py").is_file()
)
RENDER = PACKAGE_DIR / "render.py"

# Contrato fechado de identidade: exatamente estes nomes, nem um a mais. Um
# nome extra aqui é uma decisão de produto que só um dos três tomou.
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
        # As poucas chaves de tradução que dependem do que este gateway faz: o
        # 9Router e o OmniRoute renovam credencial OAuth, o LiteLLM só
        # inspeciona. Ficam aqui para que o catálogo de i18n.py possa ser o
        # MESMO TEXTO nos três -- e é: os três arquivos têm o mesmo md5.
        "PRODUCT_LABELS",
    }
)

# Tokens de PAPEL: existem nos três, com valores diferentes em cada um.
CHROMATIC_ROLES = {
    "--bg", "--surface", "--surface-2", "--line",
    "--accent", "--accent-2", "--brand-a", "--brand-b", "--text-dim",
}

# `--text` é estrutural, mas o tema o emite junto da paleta: é conferido no
# CSS DESENHADO, e não no código de render.py.
CANONICAL_TEXT_COLOR = "#e6e8ee"

# Tokens ESTRUTURAIS: existem nos três com o MESMO valor. São o que faz o
# Bootstrap obedecer à paleta em vez de trazer a dele, e por isso continuam
# escritos em render.py -- não são identidade de ninguém.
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
    """Carrega identity.py pelo caminho, sem depender do nome do pacote."""
    target = PACKAGE_DIR / "identity.py"
    spec = importlib.util.spec_from_file_location("identity_under_test", target)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tokens_of(text):
    """Extrai `--token: valor;` de um trecho de CSS ou de código."""
    return {
        m.group(1): m.group(2).strip()
        for m in re.finditer(r"(--[a-z0-9-]+)\s*:\s*([^;{}]+);", text)
    }


def tokens_written_in_render():
    """Tokens ainda declarados com valor literal dentro de render.py."""
    return tokens_of(RENDER.read_text(encoding="utf-8"))


def rendered_theme():
    """O bloco `:root` como o painel realmente o serve."""
    module = importlib.import_module(f"{PACKAGE_DIR.name}.render")
    return tokens_of(module.theme_tokens())


class IdentityContract(unittest.TestCase):
    def test_declares_exactly_the_contract_names(self):
        """Nem a menos (peça sem identidade), nem a mais (decisão de um só)."""
        declared_names = {
            name
            for name in vars(identity_module())
            if name.isupper() and not name.startswith("_")
        }
        self.assertEqual(
            declared_names,
            set(IDENTITY_CONTRACT),
            "faltando: "
            f"{sorted(set(IDENTITY_CONTRACT) - declared_names)}; sobrando: "
            f"{sorted(declared_names - set(IDENTITY_CONTRACT))}",
        )

    def test_palette_has_exactly_the_chromatic_roles(self):
        """Nove papéis, nos três. Um a mais é um componente que só este desenha."""
        palette = set(identity_module().PALETTE)
        self.assertEqual(
            palette,
            CHROMATIC_ROLES,
            f"tokens do contrato ausentes: {sorted(CHROMATIC_ROLES - palette)}; "
            f"tokens fora do contrato: {sorted(palette - CHROMATIC_ROLES)} -- se a "
            "peça é legítima, acrescente o token ao contrato dos TRÊS painéis",
        )

    def test_each_chromatic_role_is_a_literal_color(self):
        """Um `var(...)` aqui seria um papel que depende de outro para existir."""
        for token, value in identity_module().PALETTE.items():
            self.assertRegex(
                value,
                r"^#[0-9a-fA-F]{6}$",
                f"{token} precisa ser uma cor hexadecimal, e não {value!r}",
            )


class TokenContract(unittest.TestCase):
    def test_render_declares_only_structural_tokens(self):
        """Papel cromático em render.py é identidade vazando de volta para o comum."""
        declared_names = tokens_written_in_render()
        leaked = set(declared_names) & CHROMATIC_ROLES
        self.assertEqual(
            leaked,
            set(),
            f"papéis cromáticos escritos em render.py: {sorted(leaked)} -- "
            "o valor deles pertence a identity.py",
        )
        missing_vars = set(STRUCTURAL) - set(declared_names)
        self.assertEqual(missing_vars, set(), f"tokens estruturais ausentes: {sorted(missing_vars)}")

    def test_rendered_theme_is_the_palette_plus_text(self):
        """O `:root` servido ao navegador tem os nove papéis e a cor do texto."""
        expected_value = dict(identity_module().PALETTE)
        expected_value["--text"] = CANONICAL_TEXT_COLOR
        self.assertEqual(rendered_theme(), expected_value)

    def test_structural_tokens_have_canonical_values(self):
        """O que não é cor tem de ser idêntico nos três, ou o componente muda de forma."""
        declared_names = tokens_written_in_render()
        for token, expected_value in STRUCTURAL.items():
            self.assertEqual(
                declared_names.get(token),
                expected_value,
                f"{token} é estrutural: os três painéis declaram {expected_value!r}",
            )


class PaletteConsistency(unittest.TestCase):
    def test_each_chromatic_role_has_its_own_color(self):
        """Dois papéis com a mesma cor é um papel que deixou de existir.

        Se a borda e a marca valem o mesmo, elas viraram a mesma coisa na tela:
        a separação entre superfícies some, ou a marca deixa de se destacar. O
        token continua lá, mas não cumpre papel nenhum.
        """
        palette = identity_module().PALETTE

        # Espelhamento deliberado, igual nos três painéis: o gradiente da marca
        # termina exatamente na cor de destaque, então `--brand-b` repete
        # `--accent` por decisão de design, e não por descuido. Fica declarado
        # aqui para que a guarda cubra o resto sem dar falso positivo nele.
        INTENTIONAL_MIRRORS = {frozenset({"--accent", "--brand-b"})}

        by_color = {}
        for token, value in palette.items():
            by_color.setdefault(value.lower(), []).append(token)
        collisions = {
            color: sorted(ts)
            for color, ts in by_color.items()
            if len(ts) > 1 and frozenset(ts) not in INTENTIONAL_MIRRORS
        }
        self.assertEqual(collisions, {}, "papéis diferentes com a mesma cor: " + repr(collisions))

    def test_depth_ladder_rises(self):
        """bg mais escuro que surface, surface que surface-2, e a linha acima de todos."""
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
            "a escada de profundidade tem de subir: "
            + ", ".join(f"{t}={v:.0f}" for t, v in zip(ladder, values)),
        )

    def test_favicon_uses_the_surface_tone(self):
        """A moldura do ícone é `--surface`: a cor-base fica escura demais em 32px."""
        ident = identity_module()
        self.assertEqual(
            ident.FAVICON_COLOR.lower(),
            ident.PALETTE["--surface"].replace("#", "%23").lower(),
            "o fundo do favicon é o tom de superfície do tema, percent-encoded",
        )


if __name__ == "__main__":
    unittest.main()
