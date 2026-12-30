"""Run both CI suites without allowing an empty run or a skipped test."""

import argparse
import os
from pathlib import Path
import subprocess
import unittest


def checkout_peers():
    root = Path.cwd()
    for name in ("9RTKSync", "LiteLlmRTKSync", "OmniRTKSync"):
        peer = root.parent / name
        if peer == root:
            continue
        # Only read the other projects' source files for the comparison tests.
        subprocess.run([
            "git", "clone", "--depth=1", "--no-tags", "--branch=main",
            "--sparse", "--filter=blob:none", f"https://github.com/pathbit/{name}.git", peer,
        ], check=True)
        subprocess.run(["git", "sparse-checkout", "set", "src"], cwd=peer, check=True)
        subprocess.run(["git", "rev-parse", "HEAD"], cwd=peer, check=True)


def cases(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from cases(test)
        else:
            yield test


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--docker", action="store_true")
    args = parser.parse_args()
    if args.docker:
        if not os.environ.get("TEST_DOCKER_IMAGE"):
            parser.error("Set TEST_DOCKER_IMAGE to the built image")
        suite = unittest.defaultTestLoader.discover("tests", "test_container.py")
    else:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            checkout_peers()
        # The Docker job runs this module on both interpreters against one build.
        discovered = unittest.defaultTestLoader.discover("tests")
        suite = unittest.TestSuite(
            test for test in cases(discovered) if type(test).__module__ != "test_container"
        )

    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.testsRun or result.skipped or not result.wasSuccessful():
        raise SystemExit("CI requires every test in the suite to run and pass")
