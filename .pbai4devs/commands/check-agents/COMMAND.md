---
description: Checks the structure, tests, and local tools of the agents.
---

# Check agents

Prerequisite: Node.js 24+. At the project root, run in this order:

```console
node .pbai4devs/scripts/check-resources/SCRIPT.mjs
node .pbai4devs/scripts/prepare-tools/SCRIPT.mjs check base
```

The first script checks the catalog, the [resources][resources], and the pointers
in the current manifest. When you add native client YAML, first go through the
CLI in the [sync](../sync/COMMAND.md) flow to include it. Use the
same flow to fix differences. The second script checks the
[existing tools][tools].
When there are test suites in `scripts/<name>/tests/`, also run the
[infrastructure tests][infra]:
`node .pbai4devs/scripts/test-infrastructure/SCRIPT.mjs`.
When you change the catalog, installation, or synchronization, also run
`node .pbai4devs/scripts/test-maturity/SCRIPT.mjs run`.

Return the result of each step and the evidence in `.agent-tests/`. On
`partial`, report the case, its reason, and the environment where the proof must
run. Web proof uses [test-browser](../test-browser/COMMAND.md).

[resources]: ../../scripts/check-resources/README.md
[infra]: ../../scripts/README.md#infrastructure-script
[tools]: ../../scripts/prepare-tools/README.md
