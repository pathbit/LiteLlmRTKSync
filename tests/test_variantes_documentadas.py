"""A página de variantes de gateway tem de existir, estar ligada e bater com o código.

Quem chega com um LiteLLM componentizado, ou com um gateway escrito em Rust,
procura uma resposta só: funciona, e o que eu configuro? A resposta mora em
`docs/wiki/Gateway-Variants.md`. Se a página some, deixa de ser ligada pelo
índice, perde a linha de uma variante medida ou deixa de citar um gateway que a
mensagem do cliente recusa pelo nome, nada mais quebra — e o leitor fica sem ela.
"""

import os
import re
import unittest

from litellm_rtksync.gateway import ORIENTACAO_SEM_API_ADMINISTRATIVA

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WIKI = os.path.join(RAIZ, "docs", "wiki")
PAGINA = "Gateway-Variants.md"
DIVISOR_DE_IDIOMA = "# Em português"

# Uma linha da tabela por variante medida. O marcador é o que identifica a
# variante na primeira coluna, escrito igual nas duas metades da página.
VARIANTES = {
    "proxy Python": "Python",
    "gateway Rust na frente do proxy": "LITELLM_RUST_FIRST",
    "componentizado (gateway e backend)": "backend",
    "litellm-gateway sozinho": "litellm-gateway",
    "litellm-rs": "litellm-rs",
    "litellm-rust": "litellm-rust",
}


def ler(nome: str) -> str:
    with open(os.path.join(WIKI, nome), encoding="utf-8") as f:
        return f.read()


def metades() -> list:
    """A página em inglês e a mesma página em português."""
    texto = ler(PAGINA)
    assert DIVISOR_DE_IDIOMA in texto, f"{PAGINA} sem a metade em português"
    return texto.split(DIVISOR_DE_IDIOMA, 1)


def primeiras_colunas(texto: str) -> list:
    """A primeira célula de cada linha de tabela, fora a régua do cabeçalho."""
    return [
        linha.split("|")[1]
        for linha in texto.splitlines()
        if linha.startswith("|") and not linha.startswith("| :---")
    ]


class TestVariantesDocumentadas(unittest.TestCase):
    def test_the_page_exists_and_the_indexes_link_to_it(self):
        self.assertTrue(os.path.isfile(os.path.join(WIKI, PAGINA)), f"falta docs/wiki/{PAGINA}")
        for indice in ("_Sidebar.md", "Home.md"):
            self.assertIn(f"({PAGINA})", ler(indice), f"{indice} não liga {PAGINA}")

    def test_every_measured_variant_has_a_table_row_in_both_languages(self):
        for metade in metades():
            colunas = primeiras_colunas(metade)
            for variante, marcador in VARIANTES.items():
                self.assertTrue(
                    any(marcador in celula for celula in colunas),
                    f"nenhuma linha da tabela para a variante: {variante}",
                )

    def test_every_gateway_the_client_refuses_by_name_is_on_the_page(self):
        recusados = re.findall(r"litellm-[a-z]+", ORIENTACAO_SEM_API_ADMINISTRATIVA)
        self.assertTrue(recusados, "a mensagem do cliente não nomeia gateway algum")
        for metade in metades():
            for nome in recusados:
                self.assertIn(nome, metade, f"a página não cita o gateway recusado: {nome}")


if __name__ == "__main__":
    unittest.main()
