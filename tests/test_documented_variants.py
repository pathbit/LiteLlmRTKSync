"""The gateway variants page has to exist, be linked and agree with the code.

Someone who arrives with a split LiteLLM deployment, or with a gateway written in
Rust, has one question: does it work, and what do I set? The answer lives in
`docs/wiki/Gateway-Variants.md` and its translations. If the page disappears,
drops out of the index, loses the row of a measured variant or stops naming a
gateway that the client's message refuses by name, nothing else breaks -- and the
reader is left without it.
"""

import os
import re
import unittest

from litellm_rtksync.gateway import NO_ADMIN_API_GUIDANCE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WIKI = os.path.join(ROOT, "docs", "wiki")
PAGE = "Gateway-Variants.md"
# The Portuguese page is required. Any other translation is checked once it exists.
REQUIRED_TRANSLATION = "Gateway-Variants-pt-BR.md"

# One table row per measured variant. The marker identifies the variant in the
# first column and is written the same way in every language.
VARIANTS = {
    "Python proxy": "Python",
    "Rust gateway in front of the proxy": "LITELLM_RUST_FIRST",
    "componentized (gateway and backend)": "backend",
    "litellm-gateway alone": "litellm-gateway",
    "litellm-rs": "litellm-rs",
    "litellm-rust": "litellm-rust",
}


def read(name: str) -> str:
    with open(os.path.join(WIKI, name), encoding="utf-8") as f:
        return f.read()


def pages() -> dict:
    """The English page and every translation of it, by file name."""
    stem = PAGE[: -len(".md")]
    names = sorted(n for n in os.listdir(WIKI) if n.startswith(stem + "-") and n.endswith(".md"))
    assert REQUIRED_TRANSLATION in names, f"missing docs/wiki/{REQUIRED_TRANSLATION}"
    return {name: read(name) for name in [PAGE, *names]}


def first_columns(text: str) -> list:
    """The first cell of every table row, leaving out the rule under the header."""
    return [
        line.split("|")[1]
        for line in text.splitlines()
        if line.startswith("|") and not line.startswith("| :---")
    ]


class TestDocumentedVariants(unittest.TestCase):
    def test_the_page_exists_and_the_indexes_link_to_it(self):
        self.assertTrue(os.path.isfile(os.path.join(WIKI, PAGE)), f"missing docs/wiki/{PAGE}")
        for index in ("_Sidebar.md", "Home.md"):
            self.assertIn(f"({PAGE})", read(index), f"{index} does not link {PAGE}")
        for name in pages():
            self.assertIn(f"({name})", read("_Sidebar.md") + read(PAGE), f"nothing links {name}")

    def test_every_measured_variant_has_a_table_row_in_every_language(self):
        for name, text in pages().items():
            columns = first_columns(text)
            for variant, marker in VARIANTS.items():
                self.assertTrue(
                    any(marker in cell for cell in columns),
                    f"{name} has no table row for the variant: {variant}",
                )

    def test_every_gateway_the_client_refuses_by_name_is_on_the_page(self):
        refused = re.findall(r"litellm-[a-z]+", NO_ADMIN_API_GUIDANCE)
        self.assertTrue(refused, "the client's message names no gateway")
        for name, text in pages().items():
            for gateway in refused:
                self.assertIn(gateway, text, f"{name} does not name the refused gateway: {gateway}")


if __name__ == "__main__":
    unittest.main()
