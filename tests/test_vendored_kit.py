"""The scripts under .pbai4devs are the ones the kit lock lists, byte for byte.

A kit update drops from the lock what it no longer installs: a copy left behind is
old code that no hash check covers.
"""

import hashlib
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestVendoredKit(unittest.TestCase):
    def test_every_vendored_script_is_listed_in_the_lock_with_its_content(self):
        kit = ROOT / ".pbai4devs"
        listed = json.loads((kit / "source-lock.json").read_text(encoding="utf-8"))["files"]
        stale = [
            path.relative_to(ROOT).as_posix()
            for path in sorted((kit / "scripts").rglob("*.mjs"))
            if "node_modules" not in path.parts
            and listed.get(path.relative_to(ROOT).as_posix()) != hashlib.sha256(path.read_bytes()).hexdigest()
        ]

        self.assertEqual(stale, [])


if __name__ == "__main__":
    unittest.main()
