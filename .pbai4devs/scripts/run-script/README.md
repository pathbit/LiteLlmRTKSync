---
description: Common runner for the project's Node scripts.
---

# Run a script

Use Node 24+ with a folder or file from the repository. Short names are looked
up first in the project root. To call a kit automation, pass the explicit path
under `.pbai4devs/scripts/`. The command works on all three OSs:

```console
cd .pbai4devs/scripts/prepare-tools
node BOOTSTRAP.mjs --execute --plan .pbai4devs/scripts/prepare-tools/SCRIPT.mjs
node BOOTSTRAP.mjs --execute .pbai4devs/scripts/prepare-tools list
cd ../../..
```

`--execute` prepares Node/npm, diagnoses, and only then calls the selector. A
failed diagnosis stops the operation, even if the cause is an invalid tool
configuration unrelated to the target; inspect the failure. A successful
diagnosis means that the inventory finished, not that all the target's
dependencies are ready. With `--no-install`, the bootstrap uses the current
runtime, the first Node in PATH, or the cache, as long as it is compatible,
without downloading or installing the runtime.
This option does not restrict network access or installations made by the
diagnosis or the child script. The plan also does not download, install, or
diagnose, and it uses the same runtime options.
The target, its arguments, and the exit code are preserved.
On standard output, `--execute` combines the runtime path, the diagnosis, the
selector header, and the output of the target; it is neither a single JSON nor
the raw output of the target. The direct selector also includes its own header.

Use `--raw` before the script name to send the kit's metadata and diagnosis to
stderr, keeping the output of the target on stdout:

```sh
node .pbai4devs/scripts/run-script/SCRIPT.mjs --raw .pbai4devs/scripts/inspect-project/SCRIPT.mjs
cd .pbai4devs/scripts/prepare-tools
node BOOTSTRAP.mjs --execute --raw .pbai4devs/scripts/inspect-project/SCRIPT.mjs
cd ../../..
```

In this mode, runtime, plan, diagnosis, and header go to stderr, along with the
errors of the target; stderr may contain mixed formats. Without other output
from the environment, `--raw --plan` and `--raw --help` leave stdout empty and
show the plan or help on stderr.
Options after the name belong to the target, including `--raw` and `--plan`.

Preloads or instrumentation in the environment, such as `NODE_OPTIONS`, can
write to stdout before the kit processes `--raw`, even in a plan or help, or
interfere with identifying the runtime. To process strict bytes, control that
environment; the kit preserves `NODE_OPTIONS` and does not remove it
automatically.

With Node 24+ already available, the selector can be called directly:

```console
node .pbai4devs/scripts/run-script/SCRIPT.mjs --plan .pbai4devs/scripts/prepare-tools/SCRIPT.mjs
node .pbai4devs/scripts/prepare-tools/SCRIPT.mjs list
```

`--plan` shows the file without running it. The arguments and the exit code are
preserved; failures do not try another runtime. Shell/Python scripts and
symbolic links are refused. Existing `.js`/`.cjs` files use the same Node.

With Node 18+, the [JavaScript bootstrap](../prepare-tools/BOOTSTRAP.md)
accepts `--runtime-only` and prepares Node 24+ before the requested operation.
Without Node/npm, the agent first installs the runtime through the operating
system. The default mode of the bootstrap also prepares the tools; reserve it
for setup.

`test-browser` keeps the Playwright executor set in `SCRIPT.conf`; without
`--plan`, it returns 69 so that the agent uses the connector, without running
the file.
When present, `SCRIPT.conf` requires a single `executor=node` or
`executor=playwright-mcp` entry; `#` comments are allowed. Empty, unknown, or
duplicated settings fail before any script runs.
