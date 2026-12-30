"""The --help text cannot announce a factory credential.

The repository already guaranteed that the screen does not show "admin / pathbit"
(test_web_security), but `--help` was left out of the guard and kept printing
"(default: pathbit)" -- in a versioned file, on a line every operator reads
before bringing the service up. An announced factory password becomes the real
password of every installation that copied and pasted it.

What made the original case worse: the value was also false. The real default is
an empty string, and the dashboard generates a recovery credential on first boot.
"""

import os
import pathlib
import re
import secrets
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCE_DIR = ROOT / "src" / "litellm_rtksync"

# Known factory passwords of the gateways this project follows. The REAL password
# of the installation does not go here: it is read from .env at run time, right
# below. The first version of this file carried the real value written by hand --
# a test created to prevent a credential in a versioned file carrying one, which
# is the kind of irony that goes unnoticed for months.
FACTORY_CREDENTIALS = ("pathbit", "123456", "changeme", "admin123")


def passwords_from_env(root):
    """Reads from .env (gitignored) what can NEVER appear in a versioned file.

    Stronger than a fixed list: it protects the password the operator chose,
    whatever it is, and not only the ones someone remembered to write here.
    """
    env = root / ".env"
    if not env.exists():
        return set()
    found_values = set()
    for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        # Only what is a credential, and only if it is specific enough for a search not
        # to give a false positive on ordinary text.
        if len(value) >= 8 and any(
            mark in key.upper()
            for mark in ("PASSWORD", "SECRET", "TOKEN", "KEY", "PASSWD")
        ):
            found_values.add(value)
    return found_values


def git(root, *args):
    # A test launched from a hook must never stage files in the caller's index.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return subprocess.check_output(["git", "-C", root, *args], env=env, stderr=subprocess.PIPE)


def credential_files(root):
    passwords = passwords_from_env(root)
    if not passwords:
        return []
    findings = []
    for name in git(root, "ls-files", "-z").split(b"\0"):
        if not name:
            continue
        path = root / os.fsdecode(name)
        if path.is_file() and not path.is_symlink():
            text = path.read_text(encoding="utf-8", errors="ignore")
            if any(password in text for password in passwords):
                findings.append(path)
    return findings


class HelpNeverPublishesCredentials(unittest.TestCase):
    def test_no_help_text_quotes_a_factory_credential(self):
        finding_count = []
        for file_path in sorted(SOURCE_DIR.rglob("*.py")):
            for number, line in enumerate(file_path.read_text(encoding="utf-8").splitlines(), 1):
                if "help=" not in line and "add_argument" not in line:
                    continue
                for value in FACTORY_CREDENTIALS:
                    if re.search(rf"\b{re.escape(value)}\b", line, re.IGNORECASE):
                        finding_count.append(f"{file_path.relative_to(ROOT)}:{number}: {line.strip()[:90]}")
        self.assertEqual(
            finding_count,
            [],
            "help text announcing a credential:\n  " + "\n  ".join(finding_count),
        )

    def test_the_default_password_in_code_stays_empty(self):
        """If someone reintroduces a default, the help text goes back to lying."""
        config = (SOURCE_DIR / "config.py").read_text(encoding="utf-8")
        self.assertRegex(
            config,
            r'dashboard_password:\s*str\s*=\s*""',
            "the default has to be empty: any value here is a factory credential",
        )

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_no_real_password_appears_in_a_tracked_file(self):
        """Exercise both outcomes even on a clean checkout without an operator .env."""
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            git(root, "init", "--quiet")
            password = secrets.token_hex(20)
            (root / ".env").write_text(f'DASHBOARD_PASSWORD="{password}"\n', encoding="utf-8")
            tracked = root / "dashboard help.txt"
            tracked.write_text("Safe help text", encoding="utf-8")
            git(root, "add", "--", tracked.name)
            self.assertEqual(credential_files(root), [])

            tracked.write_text(f"Accidental disclosure: {password}", encoding="utf-8")
            git(root, "add", "--", tracked.name)
            self.assertEqual(credential_files(root), [tracked])

        self.assertEqual(len(credential_files(ROOT)), 0, "A tracked file contains a credential from .env")


if __name__ == "__main__":
    unittest.main()
