---
name: validate-adversarially
description: Confirms or refutes specific failure hypotheses in the requirements, the change or the proof.
---

# Validate adversarially

Read the scope, the change and the evidence. Prioritize failure hypotheses by
likelihood and impact. Consider invalid data, boundaries, permissions,
missing states, dependencies and concurrency when applicable.

Test with authorized data and environment, preferring isolation and
non-destructive checks. Use independent review when available and authorized.
Otherwise, do a second critical reading and state that limitation. Check the
exit code of the test, including when you filter the output in a pipeline.
Route security questions to
[review-security](../../security/review-security/SKILL.md).

Report scenario, observation, impact, location and confidence. State confirmed
failures, hypotheses and pending tests. Restrict the conclusion to the observed
coverage and treat impacts without proven exposure as conditional.
Rerun the relevant check after the fix.
