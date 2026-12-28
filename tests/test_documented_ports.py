"""The ports cited in the documentation have to be the ones compose publishes.

A compose example embedded in the README that diverges from the real file is
worse than no example: the reader copies it, brings it up, and is left with two
truths — the one in the text and the one in the stack. That is what happened when
the ports changed and the examples were left behind.

This test reads the ports that the repository's compose files really publish and
requires every `- "127.0.0.1:X:Y"` block cited in the documentation to be one of
them.
"""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RX_PORT = re.compile(r'-\s*"127\.0\.0\.1:(\d+):(\d+)"')


def composes():
    for name in sorted(os.listdir(ROOT)):
        if name.startswith("docker-compose") and name.endswith((".yml", ".yaml")):
            yield os.path.join(ROOT, name)


def documentation():
    for base in (ROOT, os.path.join(ROOT, "docs", "wiki")):
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            if name.endswith(".md"):
                yield os.path.join(base, name)


def port_mappings(path):
    with open(path, encoding="utf-8") as f:
        return set(RX_PORT.findall(f.read()))


class TestDocumentedPortsMatch(unittest.TestCase):
    def test_every_port_mapping_in_the_docs_matches_a_compose(self):
        actual = set()
        for c in composes():
            actual |= port_mappings(c)
        self.assertTrue(actual, "nenhum mapeamento de porta encontrado nos composes")

        mismatched = []
        for doc in documentation():
            for host, internal_port in port_mappings(doc):
                if (host, internal_port) not in actual:
                    mismatched.append(
                        f"{os.path.relpath(doc, ROOT)}: 127.0.0.1:{host}:{internal_port} "
                        f"não corresponde a nenhum compose deste repositório"
                    )
        self.assertEqual(
            mismatched,
            [],
            "documentação e compose discordam:\n  " + "\n  ".join(mismatched),
        )


if __name__ == "__main__":
    unittest.main()
