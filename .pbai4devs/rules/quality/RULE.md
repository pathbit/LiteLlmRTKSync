---
trigger: always_on
description: Project standards for tests, evidence, and Markdown.
---

# Quality

Version test code and fixtures in `tests/`; tests of the agent infrastructure
live in `.pbai4devs/scripts/<name>/tests/`. Do not version
results, reports, screenshots, or temporary artifacts: use `.agent-tests/`,
ignored directories, or a temporary folder outside the repository. Report any
required checks you cannot run.

Use `verify-work` to prove changes. Web changes require testing
the real flow in the browser; desktop requires opening and testing the
application. Reviewed code, a build, or an isolated fixture does not replace
this functional proof.

Start new Markdown files with YAML frontmatter suited to the type and an
H1 title; preserve the metadata the tool requires. In existing human
documents, keep the format and content: do not reformat them just to
impose this standard.

The root `.gitignore` belongs to the project and the kit does not change it. The
[gitignore template](../../templates/gitignore/TEMPLATE.md) is optional for
project rules. `.pbai4devs/.gitignore` controls the hub; the generator protects
the derived files outside it in local Git. Without Git, this protection
stays pending until `git init` and synchronization; run both before you add
files to the index. Use Git to check both the allowed files and the ignored
artifacts.
Shared scripts must be versioned; local results must be ignored.
Ignore downloaded tool content while keeping `TOOL.json`, the tools' own
scripts, and guides. Do not hide scripts, fixtures, or templates through generic
names or extensions. Any file or folder named `.playwright*` is ignored, in any
letter case, including `.playwright-mcp`.
