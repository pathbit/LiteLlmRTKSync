---
name: model-threats
description: Identifies the assets, trust boundaries and threats of the approved scope.
---

# Model threats

Read the related product documents, design and code. First gather the questions
about data, actors, privileged operations and environment limits. Record what
is fact, hypothesis or missing information; do not invent architecture.

Map the assets, inputs, flows and trust boundaries. For each threat, describe
the precondition, abuse path, impact, control and observable test.
Prioritize what the design actually allows: cross-user access, privilege
escalation, data leaks, injection and resource abuse.

Use the [review template](../../../templates/security-review/TEMPLATE.md)
as support and the [auditor](../../../agents/security-auditor/AGENT.md) for
review. If the project needs a permanent document, agree on its location with
the user and follow
[update-documentation](../../project/update-documentation/SKILL.md).
Drafts and evidence stay in `.agent-tests/security/`.

Output: prioritized threats, existing controls, gaps and test criteria.
The threat model guides [review-security](../review-security/SKILL.md); it does
not prove that the controls have been implemented or tested.
