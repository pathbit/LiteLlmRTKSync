---
name: run-script
description: Identifies installed tools and runs scripts with the compatible interpreter.
---

# Run script

With Node 18+ and npm, use the bootstrap to prepare Node 24+, diagnose and
run the requested script, in that order. The minimum of 24 applies to Node;
check npm separately and report its version only when you have measured it:

```sh
node .pbai4devs/scripts/prepare-tools/BOOTSTRAP.mjs --execute <script> [arguments...]
```

If the diagnosis fails, inspect the cause; the script is not run. A successful
diagnosis means the inventory completed, not that dependencies are necessarily
ready. `--execute --no-install`
only skips downloading and installing the runtime; it uses the current one, the
first Node on PATH or the cached one, if compatible. It does not restrict the
diagnosis or the child script. When network access or
installations are forbidden, run only steps proven compatible with
those restrictions or use adequate isolation. Without Node/npm, install them
through the OS mechanism when authorized. Preserve the requested operation and
arguments.

Prefer existing scripts. Use `--execute --plan <script>` to preview the
execution without installing or diagnosing; the plan uses the same runtime
options. Check prerequisites, effects and authorization, then run it without
`--plan`.
The direct selector remains available and does no preparation or diagnosis.
The bootstrap output combines runtime information, diagnosis and execution;
identify each part before reporting the script result.
To redirect the kit's metadata and diagnosis to stderr, use `--raw` before the
name; errors also share stderr. With no extra output from the environment, plans
and help in raw mode leave stdout empty. Preloads in `NODE_OPTIONS` can write
to stdout before the kit does; for strict bytes, control the environment without
changing it automatically. Arguments after the name belong to the target.
See the [reference](../../../scripts/run-script/README.md).

If the output reports `playwright-mcp`, use the connector as described in the
[reference](../../../scripts/test-browser/REFERENCE.md). Do not run that
file as Node. Without the required connector, report the prerequisite.

Version reusable automations and their tests; save only diagnostics,
reports and screenshots in `.agent-tests/`. Summarize the command, result and
failures; read full outputs only to investigate problems.
