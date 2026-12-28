---
description: Updates or checks the agents' shared pointers.
---

# Sync

Input: the CLI `sync` uses the local sources and does not imply `--force`;
`update` uses the sources from the version of the package you run.
Prerequisite: Node.js 24+.

Follow [sync-agents](../../skills/project/sync-agents/SKILL.md):
review the CLI plan, apply it, and check. Rebuilding repairs
pointers and removes obsolete outputs that are proven to belong to the kit.
Additional resources, settings, folders, and human links are preserved,
including on name collisions. The local backup does not replace Git history.
After you repair, also run `--check`. If the CLI is not on PATH, use the
version recorded in `.pbai4devs/state/agentdevkit.json`. Add
`sync --dry-run`, `sync`, or `sync --check` to the command below.

```sh
npx --yes --ignore-scripts --package=@pathbit/agentdevkit@VERSION agentdevkit
```

The direct script uses the existing manifest and does not automatically include
new native YAML files. Respect the selected clients. To change the saved
selection, use `agentdevkit agents <list>`; syncing does not enable all clients.

Output: updated pointers or the differences found. Templates,
scripts, tools, state, tests, documents, and guides stay out of the mirrors.

## Migrate Copilot commands

The legacy format `format|.github|commands|prompt` (`formato|...` in a manifest
from an earlier version) generates command skills, triggered manually, in
`.github/skills/<name>/SKILL.md`. In a manifest maintained by the project,
replace this format with `format|.github|commands|command-skill`.

If synchronization refuses an explicit `native|.github/prompts/...` mapping
(`nativo|...` in a manifest from an earlier version), check which command it
points to. Keep the command source in `.pbai4devs/commands/`, use the
`command-skill` format, and remove from the manifest only the mapping line you
replaced.

Before you apply, check `preserved` in the output of `sync --dry-run --json`.
Your own or edited prompts stay in the project and may keep the VS Code
migration notice visible. Check the paths shown before you move them.
After you apply, run `sync --check` and invoke the command in Copilot with the
project open.
