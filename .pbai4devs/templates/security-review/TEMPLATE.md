---
description: Template for security context, threats, findings and proof.
status: template
---

# Security review

Fill it in with facts from the authorized scope. Results and drafts stay in
`.agent-tests/security/`; agree on where permanent documentation goes.
This template complements the scanners' JSON report without replacing their
proof.

## Context

Target, change, environment, assets, actors, operations and trust boundaries.
Record sources, hypotheses and questions; do not fill gaps with assumptions.

## Threats and controls

| Threat | Precondition | Impact | Existing control | Required test |
| --- | --- | --- | --- | --- |
| TBD | To be confirmed | To be confirmed | Evidence | Expected result |

## Findings

| ID | Location | Evidence without secrets | Confidence | Status | Next action |
| --- | --- | --- | --- | --- | --- |
| SEC-001 | File/line | Evidence | To be assessed | To be triaged | Owner |

## Validation

Criterion, command or scenario, result, proof path and limitations.
Separate what passed, failed, does not apply and was not run.
Record the independent review and the residual risk before finishing.
