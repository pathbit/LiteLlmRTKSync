---
description: Discovery of external skills with the official CLI.
---

# Skills

Origin: [Vercel Labs](https://github.com/vercel-labs/skills). MIT; Node 24+.
Configuration and `latest` channel: [TOOL.json](TOOL.json).

```console
node .pbai4devs/tools/skills/SCRIPT.mjs install
node .pbai4devs/tools/skills/SCRIPT.mjs run find testing
node .pbai4devs/tools/skills/SCRIPT.mjs run add vercel-labs/agent-skills --list
```

Use `find` and `add <source> --list` for discovery. Imports follow
`create-skill` and `sync-agents`, preserving the source in `.pbai4devs`.
`use <source>@<skill>` without `--agent` prints the prompt without installing or
launching another agent.
`add` without `--list`, `update`, and `sync` change skills, links, copies, or
locks; they require a specific request. Telemetry is disabled with
`DISABLE_TELEMETRY=1`; state is in `.local/state/` through `XDG_STATE_HOME`.

[Common operations and platforms](../README.md).
