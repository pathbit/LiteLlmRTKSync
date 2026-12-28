---
description: Copied projects to test the flows at different maturity levels.
---

# Test maturity

Requires Node.js 24+ and Git. At the repository root:

```sh
npm run examples
npm run test:examples
node .pbai4devs/scripts/test-maturity/SCRIPT.mjs run
node .pbai4devs/scripts/test-maturity/SCRIPT.mjs run --case legacy
```

`prepare` only generates the copies; `run` generates and runs them. Each run
creates a new exclusive folder in the system temporary directory and prints its
path to the console. By default there are eight scenarios: agents, discovery,
planning, initial application, configured application, maintenance, legacy, and
a monorepo whose paths have spaces and accents. Use `--case` to run only one.

The npm commands of the checkout pass `--source-only`. This mode uses
`npm pack --dry-run` offline, with scripts disabled, to list the publishable
sources of the hub. The copy starts without the manifest, indexes, local
selection, mirrors, or entry files of the checkout. The report marks
`sourceMode: "package-source"`.

When you run the installed script directly, the default mode is `"project"`.
It uses the manifest or the selection saved in the project and copies the local
entry files with the checks described below.
An old route to `.gemini` prevents the copy's synchronizer from running.
Review the configuration before testing that layout.

The harness copies real resources and settings; it excludes packages, caches,
logs, test results, Playwright and temporary folders in any letter case, `.git`,
and known names of credentials and local overrides. It does not scan for secrets
semantically. Use `--output <new-path>` to choose another folder that does not
exist yet and whose parent exists. Inside the source tree, `tmp/`, `temp/`,
`.agent-tests/`, or `examples/generated/` are accepted only when Git confirms
they are ignored and the index has no files under the destination. Outside the
source tree, use a folder outside any repository. If the default temporary
directory is inside Git or if Git cannot be queried, the run fails before
copying. A destination must be new; earlier runs and projects are not replaced
or removed. Each example gets a local Git repository, with no commits and no
changed identity. The generated directory contains its own ignore file as extra
protection. If preparation fails, the index of the new run stays in `preparing`.
Scenario processes do not inherit the user's `GIT_*` variables; this keeps the
example's Git from using another directory or index named by the environment.
fsmonitor is disabled in the scenario queries and processes, without changing
the user's Git configuration.
For local output, the query respects the effective ignore configuration but
refuses variables that select another repository or index. The whole index is
examined: potentially equivalent Unicode or special names block the output when
they cannot be proven different, including on file systems with unknown rules.
This may block names that would be distinct; use the default temporary output in
that case. Indexes whose response exceeds 64 MiB are also refused instead of
assuming there are no conflicts.
In the API, `prepareExamples({ initializeGit: false })` also works without Git
for output outside the source tree: in that case the check uses only the `.git`
markers and the bare repository structure in ancestor directories. Defined
`GIT_DIR` and `GIT_WORK_TREE` variables make the run fail; a user can still
point Git commands directly at any folder. Choose a private temporary folder
outside any repository. Output inside the source tree still requires Git to
prove the ignore and query the index.
The generator checks links, the absence of Git, and the identity of the output
before and after the steps, but this is not atomic protection. A concurrent
process with permission to move directories or initialize Git in the output can
still redirect a write or put it under version control between checks. In local
output, changing the ignore rules or running `git add -f` can also version the
examples. Use a private temporary area without concurrent access; the folder is
created with mode 0700 when the OS supports it.
The `.pbai4devs` hub and the registered clients are copied. The local manifest
takes precedence. Without it, the templates respect the saved selection.
A legacy state without a selection keeps the `all` option. With neither manifest
nor state, the copy works with the hub only. `.vscode` requires registration.
The regular `AGENTS.md`, `CLAUDE.md`, and `GEMINI.md` entry files present in the
source are copied to the root. When one of them is a symbolic link, the copy
does not follow its target: it omits the original entry file and records its
name in `omittedEntrypoints` in the report. Fixture setup may later generate its
own entry file.
The templates replace only entry files with valid managed blocks; your own or
edited entry files are preserved. Without installation state, existing entry
files are copied without assuming kit ownership.
The tests resolve each pointer by the declared format of the client and
resource.

The copies keep the original catalogs in
`.agent-tests/test-maturity/original-catalogs/` and generate new operational
catalogs, without changing the source files.
Source files replaced by the fixture stay in `original-files/` in that same
folder. The report identifies each copy: the scenario is not a test of the
original project in place.
The copies do not include the product code in `bin/`, `src/`, `scripts/`, or
`tests/`, nor those folders at their old location inside the hub.
They run synchronization, repair, idempotency, resource checks, diagnosis,
inspection, and negative and positive gates. With selected clients, the repair
proof removes a managed mirror from the copy. If the selection is the hub only,
it removes the `.pbai4devs/catalog.json` catalog. In both cases, it confirms
that `--check` detects the absence, restores the original bytes, and repeats the
check.
The `syncRepair` field of the report identifies the repaired file and its log.
In two cases,
creating, editing, renaming, removing, and preserving changed indexes exercise
the whole cycle.
Applications run real HTTP tests on ephemeral ports, closed at the end. Legacy
and monorepo preserve their files.
Copied tools have no downloads: the negative check is expected.

The positive gate simulates the review verdict to test its contract; it does not
represent a human review. Approval states are synthetic data. No test certifies
production, Docker, the visual interface, or another operating system.

The index and report are in `README.md` and `REPORT.json` in the reported
folder.
Logs and proof are in `.agent-tests/` inside each example, all ignored.
Each fixture creates `.agent-tests/.gitignore` to protect these artifacts
without changing the `.gitignore` copied from the project.
