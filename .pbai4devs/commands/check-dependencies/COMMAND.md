---
description: Checks dependencies against local vulnerability databases.
---

# Check dependencies

Input: the project and its manifests/lockfiles. If a database for the ecosystems
present is missing, record the gap. Requested downloads follow
[prepare-security](../prepare-security/COMMAND.md).
Check the [collection prerequisites](../audit-security/COMMAND.md)
and run the script offline:

```console
node .pbai4devs/scripts/audit-security/SCRIPT.mjs run --checks dependencies
```

Read the exit codes and coverage in the
[script guide](../../scripts/audit-security/README.md).
For triage, use [review-security](../../skills/security/review-security/SKILL.md)
with the report and the dependency scope.
Without a suitable database or a recognized package, do not declare dependencies
approved. Triage considers version, reachability, and mitigation. Do not run
`audit fix --force` or update everything automatically; propose the smallest
verifiable fix.
