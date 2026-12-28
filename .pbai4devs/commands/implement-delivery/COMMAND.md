---
description: Routes an approved plan to implementation within scope.
---

# Implement delivery

Input: approved spec and plan, owners, and acceptance criteria.
Check the prerequisites of
[implement-spec](../../skills/specs/implement-spec/SKILL.md).
If approval or a definition is missing, go back to
[plan-delivery](../plan-delivery/COMMAND.md) at the first pending step.

Invoke the [implementer](../../agents/implementer/AGENT.md) with the files
it is responsible for. It uses the skill and the project's tests and tools;
it records remaining questions before deciding requirements.

For independent tasks, split the work among available and authorized subagents,
such as [backend](../../agents/backend-specialist/AGENT.md) and
[frontend](../../agents/frontend-specialist/AGENT.md). Give each one context,
goal, dependencies, files only it may write, and the expected proof.
The main agent integrates the changes, resolves interfaces, and checks the
results. Without delegation support, run the tasks in sequence and report that
limitation.

Output: diff, criteria, run commands, preliminary proof, and pending items.
Pass this set to [validate-delivery](../validate-delivery/COMMAND.md).
Failures go back to the implementer with the proof that failed.
