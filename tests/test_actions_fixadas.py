"""Action de terceiro entra por commit, nunca por tag.

Quem controla o repositório da action pode apontar uma tag para outro código; o
SHA de um commit não muda. O comentário ao lado guarda a versão para quem lê.
"""

import re
import unittest
from pathlib import Path

FLUXOS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
USO = re.compile(r"^\s*(?:-\s*)?uses:[ \t]*(\S+)(.*)$", re.MULTILINE)


class TestActionsFixadas(unittest.TestCase):
    def test_every_action_is_pinned_to_a_commit_with_its_version(self):
        arquivos = sorted(FLUXOS.glob("*.yml"))
        self.assertTrue(arquivos, FLUXOS)
        soltas = [
            f"{arquivo.name}: {alvo}{resto}"
            for arquivo in arquivos
            for alvo, resto in USO.findall(arquivo.read_text(encoding="utf-8"))
            if not alvo.startswith("./")
            and not (re.search(r"@[0-9a-f]{40}$", alvo) and re.fullmatch(r" # v\d+\.\d+\.\d+", resto))
        ]

        self.assertEqual(soltas, [])


if __name__ == "__main__":
    unittest.main()
