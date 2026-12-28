---
description: Verification of the shared resources and their pointers.
---

# Check resources

```sh
node .pbai4devs/scripts/check-resources/SCRIPT.mjs
node .pbai4devs/scripts/check-resources/SCRIPT.mjs --source-only
```

Requires Node 24+. Checks mirrors, front matter/H1, local links, and tool
guides. The root README may omit front matter. It ignores downloaded packages
and temporary results, including Playwright in any letter case.
Common fixtures are still checked.
It includes Markdown from the root, `docs/`, `src/`, `bin/`, `tests/`,
`scripts/`, `examples/`, and the GitHub contribution templates. It excludes
`examples/generated/`.
This collection uses only the given directory, without looking for another Git
repository. It uses the local Markdown lint when installed and reports when it
is missing. It does not install or synchronize resources.
Tests and fixtures are versioned; temporary files stay in `.agent-tests/`.

The mirror check has a 60 s limit. On a slow or busy machine, raise it with
`AGENTDEVKIT_SYNC_CHECK_TIMEOUT_MS` (milliseconds).

`--source-only` validates the sources without requiring generated catalogs,
manifest, or clients. References to derived indexes are checked against the
in-memory catalog; links to sources that do not exist are still errors.
When the checkout has `docs/maintainers/languages.md`, it also requires the
Portuguese (Brazil) and Spanish versions of every document outside
`.pbai4devs/`.
