---
name: sync-agents
description: Updates or checks catalogs and pointers after changes to shared resources.
---

# Sync agents

After you create, change, move or remove an agent source, use the CLI of the
installed version with Node.js 24+. The [sync command][command] explains
when to use the CLI plan, and the [script manual][script] covers direct use.

```sh
agentdevkit sync --dry-run --json
agentdevkit sync --json
agentdevkit sync --check --json
```

Check the plan, the conflicts and `preserved` before applying. Preserve
user-owned files, opaque links, ignore rules and the Git index. `--force`
respects the same boundaries. Review the backup before restoring any file.

The sources are in `.pbai4devs`. Sync generates the catalogs and pointers for
the saved clients. To change the selection, use `agents`. Treat the derived JSON
files and the generated manifest as outputs. Templates, scripts, tools, state,
tests and documents stay in the hub or in the project, outside the mirrors.

[command]: ../../../commands/sync/COMMAND.md
[script]: ../../../scripts/sync-agents/README.md
