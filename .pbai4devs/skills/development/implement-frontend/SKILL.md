---
name: implement-frontend
description: Changes web interfaces according to the design and proves the user flows in the browser.
---

# Implement frontend

For a task covered by a spec, follow the prerequisites, the plan and the
configuration gate of [implement-spec](../../specs/implement-spec/SKILL.md),
even for small fixes. For an authorized standalone fix, follow the existing
scope, decisions and components. Use `prepare-dev` if you need the environment.

Clarify behavior, content and accessibility according to the scope.
Consider loading, empty, error and success states, accessible semantics,
keyboard and screen sizes. Preserve the contracts with the backend and protect
data and secrets.

Use [verify-work](../../project/verify-work/SKILL.md) to test
the real interface in a browser, on desktop and mobile when applicable.
Check the flow, keyboard, console and network. Combine automated tests with
keyboard inspection for accessibility. Record evidence and pending coverage.
