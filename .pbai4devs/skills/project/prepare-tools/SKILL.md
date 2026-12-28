---
name: prepare-tools
description: Installs, updates or checks the hub's local tools, by name or group as requested.
---

# Prepare tools

Identify the operation and the selection in the [tool catalog][catalog].
Reuse Node.js 24+ and check npm. Without a compatible runtime, follow the
[bootstrap][bootstrap]. The `install-tools` bootstrap calls
`setup` once. To query or run a tool, prepare only the
runtime when needed and resume the original operation.

In the [manager][script], use `setup <selection>` to prepare and verify,
`install <name>` or `update <name>` to change an installation, and
`info`, `check` or `run <name> [arguments]` to use what exists. See
the [install command][install] to choose the initial selection.

Check the platforms in `TOOL.json`. npm updates use the official
registry. Native scanners follow the pins reviewed in the catalog. For
security, use
[prepare-security][security] to tell apart the CLI, the database and offline
execution. For browser, desktop, proxy or recording work, read the tool's guide
and check dependencies and permissions against the real flow.

Report versions, results and items that do not apply. Healthy earlier
installations are reused, or preserved on failures. A probe only proves that
the executable responds to the probe. Use [verify-work][verify] to prove that it
works for the use case.

[catalog]: ../../../tools/README.md
[bootstrap]: ../../../scripts/prepare-tools/BOOTSTRAP.md
[script]: ../../../scripts/prepare-tools/README.md
[install]: ../../../commands/install-tools/COMMAND.md
[security]: ../../../commands/prepare-security/COMMAND.md
[verify]: ../verify-work/SKILL.md
