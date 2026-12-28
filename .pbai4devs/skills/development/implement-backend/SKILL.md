---
name: implement-backend
description: Changes APIs, services or persistence with proof of the contracts and authorization.
---

# Implement backend

For a task covered by a spec, follow the prerequisites, the plan and the
configuration gate of [implement-spec](../../specs/implement-spec/SKILL.md),
even for small fixes. For an authorized standalone fix, follow the existing
scope, decisions and stack. Use `prepare-dev` if you need to prepare the
environment.

Clarify gaps about inputs, outputs, data, compatibility and failures.
Validate inputs, per-resource authorization and data isolation. Assess
concurrency, retries, limits, timeouts, migration and recovery according to the
risk. Confirm the limits that security depends on before implementing.
Preserve the legitimate contracts and protect secrets in logs.

Prove normal and negative cases with tests and, when applicable, real calls
to the API with isolated data. Declare integrations covered only by mocks or
still pending. Use [verify-work](../../project/verify-work/SKILL.md)
to record evidence for each criterion.
