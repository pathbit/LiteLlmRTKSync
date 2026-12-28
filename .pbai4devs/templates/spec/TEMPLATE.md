---
description: Specification of one increment.
status: draft
---

# Spec name

## Goal

TBD.

## Functional requirements

TBD.

## Non-functional requirements

TBD.

When there is a performance requirement, agree on the load, environment, metric
and acceptance limit before implementation. Record tolerances for correctness,
errors and resources; in the verification plan, state the baseline, command,
repetitions and how to compare results. Use percentiles only when relevant.

## Scope and out of scope

TBD.

## Technical constraints

TBD.

## Acceptance criteria

| Criterion | Observable result |
| --- | --- |
| AC-001 | TBD. |

## Verification plan

Define the proof before implementing. Evidence stays in
`.agent-tests/<spec>/<execution>/`; test code is versioned.

| Criterion | Method/command | Prerequisite | Assertion | Evidence | Status |
| --- | --- | --- | --- | --- | --- |
| AC-001 | TBD | TBD | TBD | TBD | pending |

State the URL/flow for web, the application/action for desktop or the real
command for logic/API. The assertion describes what proves the result; an exit
code alone does not prove behavior. Record `passed`, `failed`, `not-run` or
`not-applicable` in the single review report.
`not-applicable` does not approve an acceptance criterion: review the scope with
the user before removing it. Every criterion that is kept requires `passed` and
evidence before finishing.

## Documentation impact

[Documents and examples that will have to change; record no impact, with a
justification, in the review.]

## Dependencies on other specs

TBD.

## References and approval

Current PRD, UX/UI, design and configuration: TBD. Approval: pending.
