---
description: Runs offline scanners and sends their signals to contextual triage.
---

# Audit security

Input: target project, scope, and an existing report, if any. By default,
use the current project and all three checks. Reuse a report if it covers the
same state, scope, and checks. Collection requires Node.js 24+, a Git
repository, and `.agent-tests/security/` ignored and not in the index. Check the
[local script prerequisites](../../scripts/audit-security/README.md)
before you run it:

```console
node .pbai4devs/scripts/audit-security/SCRIPT.mjs run --checks secrets,dependencies,sast
```

Add `--target` only for an authorized path inside the project.
Read the status of
each check, even with exit code `0` (no findings) or `1` (findings). Exit
code `2` means an invalid run or incomplete coverage. A missing tool or database
becomes a pending item. Downloads use the separate
[prepare-security](../prepare-security/COMMAND.md) command when requested.

Output: a report without secret values in
`.agent-tests/security/<execution>/report.json`. Invoke the
[auditor](../../agents/security-auditor/AGENT.md) with the scope, the collection
result, and the report path, if one was generated. The auditor applies
[review-security](../../skills/security/review-security/SKILL.md), reuses
the proof received, and returns the diagnosis and the pending coverage. If the
profile is missing, the main agent reads the skill and triages within the
authorized scope.
