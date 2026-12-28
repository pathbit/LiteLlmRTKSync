---
description: Index of the shared agent structure.
---

# AgentDevKit resources

`.pbai4devs` (PathBit AI For Devs) is the shared source of the resources
installed by AgentDevKit.
For the work order and the commands, read [INSTRUCTIONS.md](INSTRUCTIONS.md).
The local `catalog.json` catalog is generated from the sources by the
synchronizer. It includes resources, tools, automations, templates, and
external references. The `skills.json`, `rules.json`, and `agents.json` files
are auxiliary indexes of the sources. The selected clients use their pointer
folders.
The `state/agentdevkit.json` state stores the selection in `clients`, with the
chosen IDs or one of the `all` and `none` modes. The local `mirrors.conf`
manifest records how the synchronizer maps that selection. Catalogs, manifest,
and state are local derived files. The native folders may also contain
human-written files. The team decides what to version.
In the kit repository, the product code is in `src/`, `bin/`, `tests/`, and
`scripts/release/`, at the root.
When the project versions `project.json` in this folder, read the selection in
that file, edit it there, and run `sync`. In other projects, use `agents` to
view the selection, `agents add <id>` to add clients, and `agents remove <id>`
to remove them. `none` prepares only the hub and `AGENTS.md`. `all` includes the
active clients.
The hub is complete; clients can share the folders they need.

| Folder | Purpose |
| --- | --- |
| [skills](skills/README.md) | Task procedures and their creator skills |
| [agents](agents/README.md) | Profiles for review and delegation |
| [commands](commands/README.md) | Use cases and routing |
| [rules](rules/README.md) | Guidance applied by context |
| [templates](templates/README.md) | Templates for future documents |
| [scripts](scripts/README.md) | Automations and tool selection |
| [tools](tools/README.md) | Versioned definitions and ignored local installations |
| [mcp](mcp/README.md) | Project servers and per-client synchronization |
| [external-skills][external] | Curated catalog and local downloads |

Only `SKILL.md`, `AGENT.md`, `COMMAND.md`, and `RULE.md` in their folders get
pointers in the client tools. The source is grouped; destinations use the
registered layout. See client [compatibility](COMPATIBILITY.md).
Auxiliary resources and guides stay only in `.pbai4devs`.
The kit license is in `LICENSE` inside this hub after `init` or `update`.
It comes from the package and does not replace the target project's license.
Tests for your automations go in `scripts/<name>/tests/`; keep results in a
directory the project ignores, or in a temporary one outside the repository.
The `.gitignore` in this folder controls only its own tree; the kit preserves
human-written ignore files, the index, and `.git/info/exclude`. Migration can
remove only the recognized legacy block from version 0.0.21. Clients get no new
ignore files.
Pointers and artifacts may be visible in Git. Check with `git status` and
`git check-ignore -v -- <path>`; `git ls-files -- <path>` identifies files that
are already tracked, which an ignore rule does not remove from the index.
Use the [templates](templates/gitignore/TEMPLATE.md) if the project needs
additional rules.
Use `agentdevkit plugins list` to see tools and external skills. Use their
guides to set up a local installation or to verify the origin of an entry.
[Tools](tools/README.md) · [External skills][external]

The templates go with each phase. After implementing, use
`update-documentation` and the `review-delivery` command to close documentation,
review, and evidence.

Use the [sync command](commands/sync/COMMAND.md) to update the pointers; the
script also accepts `--check` to only verify.
The [maturity examples](scripts/test-maturity/README.md) live in a temporary
folder outside Git, with copies of the structure and local reports.

[external]: external-skills/README.md
