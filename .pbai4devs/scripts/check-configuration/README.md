---
description: Checks the indicators recorded before implementation.
---

# Check configuration

```sh
node .pbai4devs/scripts/check-configuration/SCRIPT.mjs
```

To check only the preparation before the spec, add `--preparation`.
In this mode, pending technical setup does not block the check.

Read-only: without the option, it returns `1` if the state is missing,
inaccessible, ambiguous, or has pending preparation or setup. It returns `0` and
`check-evidence` when both indicators record `done`. With `--preparation`, the
same result requires only the preparation indicator.
To avoid ambiguity, it refuses complex keys and tags, anchors, aliases, or
merges at the top level of the header. Detected symbolic links are refused; the
read is not an atomic lock against simultaneous path changes.
It does not validate the whole YAML, the infrastructure, or the proof; check
them before writing. The command does not block changes made by someone who
ignores its result.

The legacy state is recognized without migration; conflicting states are
refused. Usage errors return `2`.
