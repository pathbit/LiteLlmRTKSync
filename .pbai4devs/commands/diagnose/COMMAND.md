---
description: Identifies the local environment and project structure without making changes.
---

# Diagnose

Input: the current project. With Node.js 24+ available, run
[diagnose-environment](../../scripts/diagnose-environment/) and
[inspect-project](../../scripts/inspect-project/) directly, without `--check`:

```sh
node .pbai4devs/scripts/diagnose-environment/SCRIPT.mjs
node .pbai4devs/scripts/inspect-project/SCRIPT.mjs
```

If network access is not allowed and the Docker context is not proven to be
local, pass `--no-docker-probe` to the diagnosis. If a runtime is missing, report
the prerequisite. This step only inspects and does not start the application.
Interpret the reported availability; a zero exit code does not approve missing
dependencies or tools that are not yet verified.

Output: project type, OS, available tools, and pending items. Summarize the
results; save reports in `.agent-tests/` when needed. Use
[prepare-dev](../prepare-dev/COMMAND.md) if the request includes repair or setup.
