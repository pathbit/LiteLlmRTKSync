"""The documentation must not claim what the code does not do.

Documentation ages in silence. A renamed variable, a flag dropped from the CLI, a
route that changed its name — none of this breaks a test or shows up in a review
diff. The one who finds out is the reader, when the command does not work, and
they have no way to know that the text is what is wrong.

This test runs the checker in `tools/validate_docs.py` over the whole repository
and fails when a page cites an environment variable that nobody reads, a flag the
CLI does not have, or a route the server does not serve.

Real cases that motivated this, all found this way:

- the 9RTKSync egress page described the sibling's gateway, with fields that do
  not exist here;
- the OmniRTKSync wiki announced a `/healthz` response that the server never
  returned;
- the LiteLlmRTKSync README cited a nonexistent `POST /api/sync` route.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

from validate_docs import verify  # noqa: E402


class TestDocsMatchTheCode(unittest.TestCase):
    def test_no_page_claims_something_the_code_does_not_do(self):
        mismatches = verify(ROOT, os.path.basename(ROOT))
        self.assertEqual(
            mismatches,
            [],
            "the documentation diverges from the code:\n  " + "\n  ".join(mismatches),
        )


if __name__ == "__main__":
    unittest.main()
