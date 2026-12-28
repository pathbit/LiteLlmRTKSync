---
description: Updates the agents' local tools for the current platform.
---

# Update tools

Input: `base`, `all`, a group, or a name from the
[tool index](../../tools/README.md); default: `base`.
Prerequisites: Node.js 24+ with npm and access to the official registry.

Follow [prepare-tools](../../skills/project/prepare-tools/SKILL.md).
Use the [hub manager](../../scripts/prepare-tools/README.md) with
`update <selection>`; then check the same selection with `check`. For one
tool, you can also call
`node <tool-folder>/SCRIPT.mjs` with `update` and `check`.

Output: versions, platform, changes, and failures. Installations stay only in
`.pbai4devs/tools/<name>/.local/`; keep the previous version if something fails.
