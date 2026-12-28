---
description: Gathers questions and produces a verifiable plan for the delivery.
---

# Plan delivery

Input: the goal or spec path, constraints, and existing decisions.
Without this context, gather the questions before you propose an implementation.

Invoke the [planner](../../agents/planner/AGENT.md). It uses
[next-steps](../../skills/project/next-steps/SKILL.md) to identify
the phase and route the work to the product, design, or spec skills. In an
existing project, read the real documents before you use templates.

When the scope justifies it, consult the
[architect](../../agents/architect/AGENT.md) about boundaries, alternatives,
risks, and design decisions. Identify independent tasks, dependencies, file
owners, and required proof; include backend, frontend, QA, security, and
performance when applicable. Plan subagents according to the client's
capability, without jumping ahead to later product phases.

Output: scope, questions, tasks, dependencies, files, and proof for each
criterion. Send it to the main agent to get the pending approvals. Once the spec
and the plan are approved, hand them over with the acceptance criteria to
[implement-delivery](../implement-delivery/COMMAND.md).
