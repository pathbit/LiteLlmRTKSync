---
description: Produces proof for the delivery and prepares the independent review.
---

# Validate delivery

Input: criteria, diff, existing proof, environment, and run instructions.
If an application or tool is missing, record the affected criteria and continue
with the proof that is feasible.

Invoke the [validator](../../agents/validator/AGENT.md) with
[verify-work](../../skills/project/verify-work/SKILL.md).
It uses [run-script](../../skills/project/run-script/SKILL.md) and the
real checks defined in the project. There is no universal test command.

Depending on the risk, involve [QA](../../agents/qa-engineer/AGENT.md),
[security](../../agents/security-auditor/AGENT.md), and
[performance](../../agents/performance-analyst/AGENT.md). Cover success,
boundary, and failure cases, permissions, and integration when applicable. For
backend, exercise contracts and data; for interfaces, test real flows in the
browser or on desktop. For performance, record environment, load, metrics, and
the comparison with the target. Do not make up targets or mark as approved
anything that was not run.

Output: the result for each criterion, commands, and proof in `.agent-tests/`.
Test code and fixtures can be versioned. The validator returns failures to the
implementer and hands the proof to the main agent. Once the criteria are proven,
follow [review-delivery](../review-delivery/COMMAND.md) to close out documentation,
independent review, and the gate.
