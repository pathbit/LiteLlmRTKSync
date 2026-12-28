"""A third-party action is pinned by commit, never by tag.

Whoever controls the action's repository can point a tag at different code; a
commit SHA does not change. The comment next to it keeps the version for readers.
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
