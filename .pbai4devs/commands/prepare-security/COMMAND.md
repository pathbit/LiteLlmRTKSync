---
description: Prepares local scanners and public databases for offline analysis.
---

# Prepare security

Input: the project and its dependency ecosystems, such as `npm` or `Go`.
Check for Node.js 24+ and the
[prerequisites](../../scripts/prepare-tools/README.md).

Use [run-script](../../skills/project/run-script/SKILL.md):

```console
node .pbai4devs/scripts/prepare-tools/SCRIPT.mjs setup security
node .pbai4devs/scripts/audit-security/SCRIPT.mjs update-data --ecosystems npm,Go
node .pbai4devs/scripts/audit-security/SCRIPT.mjs check
```

Choose only the ecosystems present; do not download databases on a guess.
The update uses public downloads and sends no sources or inventories.
Output: prepared tools and databases, versions, and pending items. It does not
start servers or run security tests on the application.
