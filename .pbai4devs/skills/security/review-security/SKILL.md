---
name: review-security
description: Diagnoses security risks in code or a project and reports findings, priorities and coverage.
---

# Review security

Set the scope: the project or change, sensitive data, stack and authorized
environment. Follow the [security](../../../rules/security/RULE.md) and
[local execution](../../../rules/local-execution/RULE.md) rules.

Use the collection result you have already received. If it failed, even without
a report, record the attempt and the coverage gap. If there has been no
collection yet and the review requires scanners, use the
[local script](../../../scripts/audit-security/README.md) in `run` mode
with the relevant checks. Use the [security guide](../REFERENCE.md) to
assess the controls of the scope you were given even when the scanners detect no
signals.

Use [review-authorization](../review-authorization/SKILL.md) for permissions,
[model-threats](../model-threats/SKILL.md) for new boundaries and
[adversarial validation](../../quality/validate-adversarially/SKILL.md) for
negative tests with synthetic data when applicable. Prove the controls
on the local API or interface as described in
[verify-work](../../project/verify-work/SKILL.md).

## Security report

Stop the review at diagnosis and recommendations. Present the report in the
conversation. Save a copy in `.agent-tests/security/` when that destination is
ignored and outside the index. If you need a copy without that destination, use
a private temporary folder outside Git. Cite and preserve the existing
`report.json`. Omit secrets and personal data. Use four sections:

1. **Summary and scope** with paths, environment, checks and the count of
   confirmed findings by severity. Identify and justify suspicions and
   false positives separately.
2. **Findings by risk** with ID, control, precondition, likelihood and impact.
   Justify the critical, high, medium or low severity and state confidence and
   evidence (file and line, configuration or test). For each suspicion, name
   the missing proof.
3. **What to fix first** with actions linked to the IDs, urgency based on
   exposure and impact, estimated effort and how to verify the fix.
   If there are only suspicions, prioritize getting evidence. Authorized repairs
   follow [fix-vulnerability](../fix-vulnerability/SKILL.md).
4. **Not assessed** with excluded scope, incomplete checks, reasons and
   prerequisites to resume them. Justify items that do not apply separately.
   Limit the conclusion to the proven coverage.
