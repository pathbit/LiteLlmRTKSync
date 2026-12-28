---
name: review-code
description: Examines a diff and its proof to point out defects, regressions and coverage gaps.
---

# Review code

Read the diff, contracts, acceptance criteria and relevant tests. Stay read-only
when you are the [reviewer](../../../agents/reviewer/AGENT.md). Check the
coverage before claiming that a test is missing, and preserve other people's
changes.

Prioritize concrete defects and regressions of the change. Consider data,
concurrency, failures, security and deployment according to the risk. Use
[validate-adversarially](../validate-adversarially/SKILL.md) when there is a
specific hypothesis to refute.

For each finding, give the file, line, scenario, impact and evidence.
Distinguish hypotheses from facts and limit the claim to the cases
demonstrated. State what you consulted, what you ran and the limits of the
review.
