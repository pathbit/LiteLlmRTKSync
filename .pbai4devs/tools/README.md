---
description: Catalog of CLIs and conditional tools for the agents.
---

# Tools

Each folder keeps a `TOOL.json`, a `SCRIPT.mjs`, and a guide.
The local `catalog.json` catalog maps these definitions to the install, update,
check, and run commands. When you edit definitions, run `sync-agents` and
`--check`; installed versions are kept in local state.
For npm, the installer queries `latest` and uses `--ignore-scripts`.
Native scanners use reviewed versions and SHA-256 hashes in `TOOL.json`;
`update` applies that pin. Packages and state stay in `<name>/.local/`; the
cache in `.cache/` and launchers in `bin/`, all ignored. Tools stay only in
`.pbai4devs`.

| CLI | Group | Use |
| --- | --- | --- |
| [agent-browser][browser] | base | Web automation. |
| [markdownlint-cli2][lint] | base | Markdown linting. |
| [agent-desktop][desktop] | desktop | Desktop automation. |
| [skills][skills] | discovery | Skill discovery. |
| [just-bash][bash] | shell | Shell on a virtual system. |
| [opensrc][source] | source | Dependency sources. |
| [webreel][video] | video | Browser recording scripts and videos. |
| [portless][proxy] | proxy | Proxy and stable local URLs. |
| [gitleaks](gitleaks/README.md) | security | Secrets in files and Git. |
| [osv-scanner](osv-scanner/README.md) | security | Dependencies against a local database. |
| [opengrep](opengrep/README.md) | security | Code with local rules. |
| [openspec](openspec/README.md) | workflow | Delta validation and archiving. |
| [dotcontext-mcp](dotcontext-mcp/README.md) | workflow | Local MCP server over stdio. |

`setup` installs and checks the compatible CLIs of the general selection. The
`base` group selects the browser and the linter. The `security` group selects
the three scanners. Tools in the `workflow` group require explicit selection by
name or by group. The general `all` selection skips these entries.

```console
node .pbai4devs/scripts/prepare-tools/SCRIPT.mjs setup workflow
```

Vulnerability databases are prepared separately; installing the CLI does not
turn a missing database into a clean result.
Check Node/npm with [first use][manager] before running the scripts.
The installer uses the same Node 24+ with npm on all systems. Supported
platforms are listed in each `TOOL.json`; the absence of an npm restriction does
not prove that the OS was tested.

```console
node .pbai4devs/tools/skills/SCRIPT.mjs install
node .pbai4devs/tools/skills/SCRIPT.mjs update
node .pbai4devs/tools/skills/SCRIPT.mjs check
node .pbai4devs/tools/skills/SCRIPT.mjs run --version
```

Use the same commands on macOS, Linux, and Windows. `install` reuses a healthy
installation; `update` queries `latest`; `check` verifies without network; `run`
executes without installing; `info` shows the configuration. Without an action,
help is shown. `unlock <name>` in the installer recovers only local locks of
processes that are proven to have ended; it preserves active locks and locks of
uncertain origin.
The [common installer][manager] accepts names or groups, as in `setup`,
`install base`, `update video`, `check source`, and `list`.

Setup verifies the CLI; application flows need their own specific proof.
The [security flow](../commands/audit-security/COMMAND.md) uses offline analysis
and redacted reports. Public downloads require network access, not an account.
Skills uses discovery without automatic import or symlinks. Portless is opt-in:
setup does not start a proxy. Webreel requires explicit executables to record
without downloading resources into `~/.webreel`; its guide lists the overrides.
Use state paths supported by `envPaths`, without changing `HOME`. Version tests
and recording scripts; results, videos, and screenshots stay in
`.agent-tests/`.

[browser]: agent-browser/README.md
[lint]: markdownlint-cli2/README.md
[desktop]: agent-desktop/README.md
[skills]: skills/README.md
[bash]: just-bash/README.md
[source]: opensrc/README.md
[video]: webreel/README.md
[proxy]: portless/README.md
[manager]: ../scripts/prepare-tools/README.md
