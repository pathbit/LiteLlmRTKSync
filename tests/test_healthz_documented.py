"""A documentação do /healthz tem de citar as respostas que o código produz.

A wiki anunciava `OMNIROUTE_SERVICE_UNREACHABLE` e o servidor respondia
`GATEWAY_SERVICE_UNREACHABLE`. Nada quebra: o painel funciona, o healthcheck
funciona, os testes passam. Quem perde é quem monta um alerta sobre a string
documentada — ele nunca dispara, e o silêncio parece saúde.

Este teste lê as respostas direto do fonte do servidor e exige que cada uma
apareça na documentação.
"""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER_SOURCE = os.path.join(ROOT, "src", "litellm_rtksync", "web.py")


def healthz_responses() -> set:
    """Os literais que o /healthz devolve, lidos do fonte."""
    with open(SERVER_SOURCE, encoding="utf-8") as f:
        source = f.read()
    start = source.find("def serve_healthz")
    assert start > 0, "serve_healthz nao encontrada"
    snippet = source[start:start + 1500]
    return set(re.findall(r'b"([A-Z][A-Z0-9_]+)"', snippet))


def documentation_pages():
    for folder, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in (".git", "tmp", "node_modules", "__pycache__")]
        for a in files:
            if a.endswith(".md"):
                yield os.path.join(folder, a)


class TestHealthzIsDocumented(unittest.TestCase):
    def test_every_answer_the_code_returns_is_documented(self):
        responses = healthz_responses()
        self.assertTrue(responses, "nenhuma resposta encontrada no fonte")

        documented = ""
        for p in documentation_pages():
            with open(p, encoding="utf-8") as f:
                documented += f.read()

        missing_vars = sorted(r for r in responses if r not in documented)
        self.assertEqual(
            missing_vars,
            [],
            "o /healthz responde isto e a documentacao nao cita: " + ", ".join(missing_vars),
        )

    def test_no_page_invents_an_answer_the_code_never_returns(self):
        responses = healthz_responses()
        invented = []
        # O sublinhado precisa ser aceito no meio: OMNIROUTE_SERVICE_UNREACHABLE
        # tem um segmento entre o prefixo e o sufixo, e um padrao que pare no
        # primeiro sublinhado deixa passar justamente o caso que motivou o teste.
        default = re.compile(r"`([A-Z][A-Z0-9_]*_(?:NOT_READY|UNREACHABLE|UNAVAILABLE))`")
        for p in documentation_pages():
            with open(p, encoding="utf-8") as f:
                for n, line in enumerate(f, 1):
                    for quoted in default.findall(line):
                        if quoted not in responses:
                            invented.append(os.path.relpath(p, ROOT) + ":" + str(n) + " " + quoted)
        self.assertEqual(
            invented,
            [],
            "documentacao cita resposta que o codigo nunca devolve: " + ", ".join(invented),
        )


if __name__ == "__main__":
    unittest.main()
