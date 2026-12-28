"""Action de terceiro entra por commit, nunca por tag.

Quem controla o repositório da action pode apontar uma tag para outro código; o
SHA de um commit não muda. O comentário ao lado guarda a versão para quem lê.
"""

import re
import unittest
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
USES = re.compile(r"^\s*(?:-\s*)?uses:[ \t]*(\S+)(.*)$", re.MULTILINE)


class TestActionsPinned(unittest.TestCase):
    def test_every_action_is_pinned_to_a_commit_with_its_version(self):
        files = sorted(WORKFLOWS.glob("*.yml"))
        self.assertTrue(files, WORKFLOWS)
        unpinned = [
            f"{file_path.name}: {target}{rest}"
            for file_path in files
            for target, rest in USES.findall(file_path.read_text(encoding="utf-8"))
            if not target.startswith("./")
            and not (re.search(r"@[0-9a-f]{40}$", target) and re.fullmatch(r" # v\d+\.\d+\.\d+", rest))
        ]

        self.assertEqual(unpinned, [])


if __name__ == "__main__":
    unittest.main()
