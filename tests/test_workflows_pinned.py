"""Third-party actions come in by commit, never by tag.

Whoever controls the action's repository can move a tag to other code; a commit
SHA cannot be moved. The comment beside it keeps the version readable.
"""

import re
import unittest
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
USES = re.compile(r"^\s*(?:-\s*)?uses:[ \t]*(\S+)(.*)$", re.MULTILINE)


class TestActionsArePinned(unittest.TestCase):
    def test_every_action_is_pinned_to_a_commit_with_its_version(self):
        files = sorted(WORKFLOWS.glob("*.yml"))
        self.assertTrue(files, WORKFLOWS)
        loose = [
            f"{path.name}: {target}{rest}"
            for path in files
            for target, rest in USES.findall(path.read_text(encoding="utf-8"))
            if not target.startswith("./")
            and not (re.search(r"@[0-9a-f]{40}$", target) and re.fullmatch(r" # v\d+\.\d+\.\d+", rest))
        ]

        self.assertEqual(loose, [])


class TestPinsAreKeptCurrent(unittest.TestCase):
    def test_dependabot_moves_the_pinned_actions(self):
        config = (WORKFLOWS.parent / "dependabot.yml").read_text(encoding="utf-8")

        self.assertRegex(config, r"(?m)^\s*-\s*package-ecosystem:\s*github-actions\s*$")


if __name__ == "__main__":
    unittest.main()
