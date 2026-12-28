---
description: Origin and local use of the Markdown linter.
---

# Markdownlint-cli2

Origin: [official repository](https://github.com/DavidAnson/markdownlint-cli2).
[TOOL.json](TOOL.json) defines the npm package, the `latest` channel, and a lint
probe.

```console
node .pbai4devs/tools/markdownlint-cli2/SCRIPT.mjs install
node .pbai4devs/tools/markdownlint-cli2/SCRIPT.mjs update
node .pbai4devs/tools/markdownlint-cli2/SCRIPT.mjs run README.md
```

Setup requires Node 24+/npm; it uses JavaScript, with no native binary of its
own. `check` runs lint on a valid input. The project's standards are applied in
`check-resources`; local reports stay in `.agent-tests/`.
