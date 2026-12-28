---
description: Prepares the runtime when needed and installs the selected local tools.
---

# Install tools

Input: `base`, `all`, a group, or a name from the [index](../../tools/README.md).
Choose the selection based on the request and the flow's requirements. The
manager uses `all` when the selection is omitted. For the workflow plugins,
choose `workflow` or the ID of a tool.

Without Node, install Node and npm with the operating system's mechanism. With
Node 18+ available and an incompatible runtime, follow the
[JavaScript bootstrap](../../scripts/prepare-tools/BOOTSTRAP.md) with the
tool selection. To prepare only the runtime, use `--runtime-only`.

Follow [prepare-tools](../../skills/project/prepare-tools/SKILL.md).
With Node and npm ready, use `setup <selection>` in the
[hub manager](../../scripts/prepare-tools/README.md).
The flow installs what is missing and verifies each CLI, preserving
healthy installations. Network access is required when something needs to be
installed.

Output: versions, platform, results, and items that are not applicable or failed.
Packages stay ignored in `.local/`; UI dependencies follow the task.
To get newer versions, use [update](../update-tools/COMMAND.md).
