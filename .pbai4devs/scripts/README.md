---
description: Selection and use of the shared automations.
---

# Scripts

Prerequisite: [Node.js 24+ with npm](https://nodejs.org/en/download),
preferably an LTS version. The kit's automations use `.mjs` and the same command
on macOS, Linux, and Windows. Bun is not part of the validated contract.
Version scripts and tests; keep results in `.agent-tests/` only if the project
ignores it, or use a temporary folder outside the repository.
Prepare local tools with `prepare-tools`, without global installations.
The application runtime will be decided in the design doc; this requirement is
for the agents.
With Node 18+, the [JavaScript bootstrap](prepare-tools/BOOTSTRAP.md)
prepares Node 24+ with `--runtime-only`, or chains setup, diagnosis, and
selection with [`--execute`](run-script/README.md).
Without Node/npm, the agent first installs it through the operating system.
The kit has no `.sh` or `.ps1` launchers.

At the repository root, use the script path to inspect the environment:

```sh
node .pbai4devs/scripts/diagnose-environment/SCRIPT.mjs --no-docker-probe
```

In the diagnosis, `docker.daemonStatus` and `docker.composeStatus` are
`available`, `unverified`, `not-found` (executable missing from PATH), or
`not-requested` (executable found, but probing disabled).
A failed query does not prove that the service is stopped. The query uses the
configured Docker context, which may be remote. To avoid calling Docker, use
`--no-docker-probe` with the diagnosis script. The older boolean fields remain
for compatibility.

| Name | Purpose |
| --- | --- |
| `diagnose-environment` | Available runtimes, packages, and browsers |
| `inspect-project` | Detects manifests, commands, and structure |
| `gather-spec-context` | Reads the documents configured for a spec |
| `check-configuration` | Checks the state before implementing code |
| `prepare-tools` | Installs/updates local tools |
| `manage-external-skills` | Install/check/read of local curated skills |
| `audit-security` | Offline scanners, local databases, and redacted reports |
| `review-delivery` | Checks the documentation, review, and proof of the change |
| `sync-agents` | Updates pointers; `--check` only verifies |
| `check-resources` | Markdown structure, links, and mirrors |
| `test-infrastructure` | Runs the `tests/TEST.mjs` files of the scripts with Node |
| `test-maturity` | Runs temporary scenarios outside Git |
| `test-browser` | Scenarios through the Playwright connector; see the [reference](test-browser/REFERENCE.md) |

## Infrastructure script

`test-infrastructure` writes each run to a new folder under
`.agent-tests/infrastructure/` and prints the report path. Use the printed path.
Earlier logs and reports are preserved; symbolic links in the output directories
and in suite discovery are refused. A symbolic entry in `scripts` also stops
discovery when it is not a suite. The report uses `partial` when tests are
skipped, pending, or not observable; in that case the command returns an error
so that incomplete proof does not pass as complete. The report identifies skips
by name, relative file, and reason, and says when the justification is missing.
A skip for platform reasons leaves the suite partial in the installed script.
The repository's release flow accepts only the listed cases that are covered on
the corresponding platform of the matrix.
On macOS, an ACL that is listed or cannot be verified on the output directory
stops the run before writing. These checks do not isolate the tests or guarantee
containment against concurrent path replacements or undetected ACLs.

## Local tools

Each [tool](../tools/README.md) has a `TOOL.json` and a `SCRIPT.mjs`, with the
actions `install`, `update`, `check`, `info`, and `run`.
These scripts delegate to the same installer; downloads stay in `.local/`.
`prepare-tools setup` installs and checks the compatible CLIs of the general
selection. Tools with `optIn: true` require the explicit ID or group, as in
`setup workflow`.
For a group, use `setup base`, `install base`, or `update base`;
`check base` does not install or look for new versions.
In the CLI, `plugins list` and `plugins info <id>` query the catalogs.
`plugins install <id>` and `plugins check <id>` delegate to the managers of the
installed hub and work on one entry at a time.

The selector accepts a name or a JavaScript path, passes the arguments through,
and preserves the exit code. Short names are looked up first in the project
root. To call a kit automation, use the explicit path under
`.pbai4devs/scripts/`. A failure ends the run with the same code.
`playwright-mcp` requires the connector: its `SCRIPT.js` is code for a page,
not a Node program. New automations use `.mjs`; `.bun` is not needed.
The tests of your scripts go in `<name>/tests/`; the kit's tests are not
installed.
Check that the folders for results and screenshots are ignored. Scripts,
templates, and tools have no copies in the agents.

The layouts come from `templates/clients/ADAPTERS.json` in the hub. The local
manifest `mirrors.conf` is generated from that source. The native metadata sits
next to the resources, as YAML front matter without a body. Paths are relative
to the root.
Only the four main files are sources; do not register documents.
Use `gitignore|folder` to register folders such as `.vscode`; the row does not
create a `.gitignore` for the client.

`sync-agents --force` does not authorize replacing human content. Local backups
may stay in `.agent-tests/`; review them before restoring.
`--check` does not change files.
The synchronizer also generates the full catalog and the auxiliary indexes from
the sources. Helpers and tests are listed as support, without pretending to be
commands of their own.
Existing ignore files, the index, and Git configuration are preserved; check the
visibility of derived files before adding them. State and indexes are local.
The maturity examples use local copies, without downloads or personal state.
