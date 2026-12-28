---
description: Looks for signs of exposed credentials with a local scanner.
---

# Check secrets

Input: an authorized project. Check the
[collection prerequisites](../audit-security/COMMAND.md) and run the
script offline with the tools already prepared:

```console
node .pbai4devs/scripts/audit-security/SCRIPT.mjs run --checks secrets
```

Read the exit codes and coverage in the
[script guide](../../scripts/audit-security/README.md).
For triage, use [review-security](../../skills/security/review-security/SKILL.md)
with the report and the secrets scope.
A signal does not prove that the credential is active; do not try to
authenticate with it.
Do not copy the value found into the conversation. Escalate a real secret to
whoever is responsible and use
[fix-vulnerability](../../skills/security/fix-vulnerability/SKILL.md).
Removing the text does not revoke the secret or erase copies in the history.
