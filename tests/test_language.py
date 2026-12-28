"""Planted cases for check_language.py, the language gate.

The cases live in selftest-cases.json, which check-language.test.mjs of the
Node twin reads too, so passing here and there means both programs agree on
them. The program is tools/check_language.py.

    python3 -m unittest discover -s tests -p test_language.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = next(folder for folder in (HERE, HERE.parent / "tools") if (folder / "check_language.py").is_file())
sys.dont_write_bytecode = True
sys.path.insert(0, str(TOOL))
import check_language as gate  # noqa: E402

CASES = json.loads(next(path for path in (HERE / "selftest-cases.json", TOOL / "selftest-cases.json")
                        if path.is_file()).read_text(encoding="utf-8"))
WORDS = json.loads((TOOL / "language-words.json").read_text(encoding="utf-8"))


class Verdicts(unittest.TestCase):
    rules = gate.Rules(WORDS, {})

    def check_group(self, group, reason):
        for value in CASES[group]["fail"]:
            with self.subTest(should_fail=value):
                self.assertIsNotNone(reason(value))
        for value in CASES[group]["pass"]:
            with self.subTest(should_pass=value):
                self.assertIsNone(reason(value))

    def test_names(self):
        self.check_group("names", self.rules.name_reason)

    def test_text_lines(self):
        self.check_group("lines", self.rules.text_reason)

    def test_literals(self):
        self.check_group("literals", lambda v: self.rules.identifier_reason(v) or self.rules.path_reason(v))


class HtmlSegments(unittest.TestCase):
    def test_comments_end_at_first_close_or_end_of_input(self):
        text = "<!--one--><!----><!--two<!--nested-->tail--><!--open"
        self.assertEqual(list(gate.html_comments(text)), ["one", "", "two<!--nested", "open"])
        self.assertEqual(list(gate.html_comments("<!--skip\n<!--keep-->")), ["keep"])
        self.assertEqual(list(gate.html_comments("<! --plain-->")), [])

    def test_text_between_brackets_stays_on_one_line(self):
        text = "<b>one</b> <i>two</i><br>>three<>\n<"
        self.assertEqual(list(gate.html_text(text)), ["one", " ", "two", "three"])
        self.assertEqual(list(gate.html_text("left>skip>keep<right")), ["keep"])
        self.assertEqual(list(gate.html_text("plain text")), [])


class Files(unittest.TestCase):
    def test_each_file_format(self):
        rules = gate.Rules(WORDS, CASES["config"])
        for case in CASES["files"]:
            with self.subTest(path=case["path"]):
                text = "\n".join(case["lines"]) + "\n"
                found = gate.check_content(rules, case["path"], gate.file_kind(case["path"], text), text)
                actual = ["%d %s%s" % (line, rule, "" if rule == "text" else " " + value)
                          for line, rule, _, value in found]
                self.assertEqual(sorted(actual), sorted(case["expect"]))


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class WholeRepository(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="check-language-")).resolve()
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.environment = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                                XDG_CONFIG_HOME=str(self.folder), GIT_CEILING_DIRECTORIES=str(self.folder.parent))
        case = CASES["repository"]
        self.expect = case["expect"]
        self.config = self.folder / "config.json"
        self.config.write_text(json.dumps(case["config"]), encoding="utf-8")
        self.root = self.create("repository", case["files"], case["utf16"], case["tracked"])

    def create(self, name, files, utf16=None, tracked=()):
        root = self.folder / name
        contents = {path: text.encode("utf-8") for path, text in files.items()}
        contents.update({path: text.encode("utf-16") for path, text in (utf16 or {}).items()})
        for path, data in contents.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_bytes(data)
        for arguments in (["init", "--quiet"], ["add", "--", *tracked]):
            if arguments[0] == "init" or tracked:
                subprocess.run(["git", "-C", str(root), *arguments], check=True, capture_output=True,
                               env=self.environment)
        return root

    def run_gate(self, *arguments, root=None):
        command = [sys.executable, str(TOOL / "check_language.py"), str(root or self.root),
                   "--config", str(self.config), *arguments]
        return subprocess.run(command, capture_output=True, encoding="utf-8", env=self.environment)

    def lines(self, *arguments):
        return self.run_gate(*arguments).stdout.splitlines()

    def test_findings_and_exit_status(self):
        result = self.run_gate()
        self.assertEqual(result.stdout.splitlines(), self.expect)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr,
                         "check-language: 11 findings in 11 files (path 2, name 1, text 2, parity 6)\n")

    def test_rule_groups_and_filters(self):
        self.assertEqual(self.lines("--rules", "paths"), [line for line in self.expect if "[path]" in line])
        self.assertEqual(self.lines("--rules=parity"), [line for line in self.expect if "[parity]" in line])
        self.assertEqual(self.lines("--only", "notes/**"), [line for line in self.expect if "notes/" in line])
        self.assertEqual(self.lines("--exclude", "docs/**", "--summary"),
                         ["path 2", "name 1", "text 1", "parity 0", "total 4 in 4 files"])
        self.assertEqual(self.lines("--max", "1"), self.expect[:1])

    def test_clean_repository(self):
        root = self.create("clean", {"README.md": "# Data\n", "README.pt-BR.md": "# Dados\n",
                                     "README.es.md": "# Datos\n", "src/portal.py": "base = 'data'\n"})
        result = self.run_gate(root=root)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", "check-language: clean\n"))

    def test_cannot_run(self):
        self.assertEqual(self.run_gate("--rules", "spelling").returncode, 2)
        self.assertEqual(self.run_gate("--nonsense").returncode, 2)
        self.assertEqual(self.run_gate(root=self.folder).returncode, 2)


@unittest.skipUnless(shutil.which("git") and (TOOL.parent / ".git").exists(), "needs git and a checkout")
class ThisRepository(unittest.TestCase):
    """With this repository's own allowances, the gate still fails on what it is there for."""

    def test_a_planted_comment_and_a_missing_translation_fail(self):
        root = TOOL.parent
        listing = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others",
                                  "--exclude-standard"], check=True, capture_output=True, encoding="utf-8").stdout
        with tempfile.TemporaryDirectory(prefix="check-language-") as folder:
            copy = Path(folder)
            for name in filter(None, listing.split("\0")):
                if (root / name).is_file():
                    (copy / name).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(root / name, copy / name)
            subprocess.run(["git", "init", "--quiet", str(copy)], check=True, capture_output=True)
            module = next(copy.glob("src/*/identity.py"))
            with module.open("a", encoding="utf-8") as handle:
                handle.write("# Esta linha não pode voltar ao código.\n")
            (copy / "docs" / "wiki" / "Home-es.md").unlink()

            result = subprocess.run([sys.executable, str(copy / "tools" / "check_language.py"), str(copy)],
                                    capture_output=True, encoding="utf-8")

        self.assertEqual(result.returncode, 1, result.stderr)
        planted = module.relative_to(copy).as_posix()
        self.assertTrue([line for line in result.stdout.splitlines()
                         if line.startswith(planted + ":") and "[text]" in line], result.stdout)
        self.assertIn("docs/wiki/Home.md:1: [parity] no es translation, expected docs/wiki/Home-es.md",
                      result.stdout.splitlines())


if __name__ == "__main__":
    unittest.main()
