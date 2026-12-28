"""The /healthz documentation has to quote the responses the code produces.

The wiki announced `OMNIROUTE_SERVICE_UNREACHABLE` and the server answered
`GATEWAY_SERVICE_UNREACHABLE`. Nothing breaks: the dashboard works, the
healthcheck works, the tests pass. Whoever loses is the one who sets up an alert
on the documented string — it never fires, and the silence looks like health.

This test reads the responses straight from the server source and requires each
one to appear in the documentation.
"""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER_SOURCE = os.path.join(ROOT, "src", "litellm_rtksync", "web.py")


def healthz_responses() -> set:
    """The literals that /healthz returns, read from the source."""
    with open(SERVER_SOURCE, encoding="utf-8") as f:
        source = f.read()
    start = source.find("def serve_healthz")
    assert start > 0, "serve_healthz not found"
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
        self.assertTrue(responses, "no response found in the source")

        documented = ""
        for p in documentation_pages():
            with open(p, encoding="utf-8") as f:
                documented += f.read()

        missing_vars = sorted(r for r in responses if r not in documented)
        self.assertEqual(
            missing_vars,
            [],
            "/healthz answers this and the documentation does not quote it: " + ", ".join(missing_vars),
        )

    def test_no_page_invents_an_answer_the_code_never_returns(self):
        responses = healthz_responses()
        invented = []
        # The underscore has to be accepted in the middle: OMNIROUTE_SERVICE_UNREACHABLE
        # has a segment between the prefix and the suffix, and a pattern that stops at
        # the first underscore lets through exactly the case that motivated the test.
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
            "the documentation quotes a response the code never returns: " + ", ".join(invented),
        )


if __name__ == "__main__":
    unittest.main()
