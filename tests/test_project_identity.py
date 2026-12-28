"""This project was born porting code from its siblings, and some of their identity was left over.

The log of this synchronizer was called `omnirtksync.log`, the logger answered to
`omnirtksync` and the fallback directory was `~/.omnirtksync/logs` — all copied
from OmniRTKSync and never renamed. None of this breaks a test or shows up in
review: it shows up when someone looks for this service's log and finds the name
of the other one, or worse, when both run on the same machine, point at the same
`~/.omnirtksync/logs` and write to the same file.

Prose that compares this project with its siblings is welcome and still stands —
what cannot happen is an **identifier** of this project carrying the other one's
name.
"""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE_DIR = os.path.join(ROOT, "src", "litellm_rtksync")

# Another project's name used as an identifier: file, logger, directory.
SUSPECTS = re.compile(
    r"""(?ix)
    (["'][^"']*\b(?:omni|nine)rtksync[^"']*["'])   # string with the sibling's name
    """
)


def python_files():
    for folder, dirs, files in os.walk(SOURCE_DIR):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for a in files:
            if a.endswith(".py"):
                yield os.path.join(folder, a)


class TestNoForeignProjectIdentifiers(unittest.TestCase):
    def test_no_sibling_name_is_used_as_an_identifier(self):
        finding_count = []
        for path in python_files():
            with open(path, encoding="utf-8") as f:
                for n, line in enumerate(f, 1):
                    for snippet in SUSPECTS.findall(line):
                        finding_count.append(f"{os.path.relpath(path, ROOT)}:{n}  {snippet}")
        self.assertEqual(
            finding_count,
            [],
            "identifier with the name of another project:\n  " + "\n  ".join(finding_count),
        )

    def test_the_log_file_carries_this_project_name(self):
        from litellm_rtksync.logs import LOG_FILE_NAME

        self.assertEqual(LOG_FILE_NAME, "litellmrtksync.log")

    def test_the_fallback_directory_is_this_project_s(self):
        """The fallback directory carries the short name of THIS product, not the sibling's.

        It checks the resolved value, not the text of the module: since the canon the
        short name comes from `identity.py`, so the literal no longer appears in
        `logs.py` — and a test that looked for the literal would start failing exactly
        the fix that made it disappear.
        """
        import os

        from litellm_rtksync import logs

        # Without LOG_DIR and without a database, the destination is the user's home.
        previous = os.environ.pop("LOG_DIR", None)
        try:
            target = logs.resolve_log_dir()
        finally:
            if previous is not None:
                os.environ["LOG_DIR"] = previous
        self.assertIn(".litellmrtksync", target)


if __name__ == "__main__":
    unittest.main()
