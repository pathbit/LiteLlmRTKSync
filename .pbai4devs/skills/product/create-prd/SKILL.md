---
name: create-prd
description: Works with the user to define the product's problem, audience, scope and success criteria.
---

# Create PRD

Check the preparation and its evidence in
`.pbai4devs/state/configuration/STATE.md`. An installation upgraded from an
earlier version keeps using `.pbai4devs/state/configuracao/ESTADO.md` when that
file exists; never create both. If preparation is not proven, route to
`configure-project` before writing or asking about the product.
The technical setup may stay pending. Use the saved clients and language,
unless the request chooses otherwise. Check the files before reporting gaps.

Use `update-documentation` and reuse what exists. Gather questions about the
problem, audience, goals, scope, requirements, constraints, priorities and
success criteria. Use facts, user decisions and explicit assumptions.
Create the document when the product starts. Fill gaps in `documents.prd`
with the [PRD template](../../../templates/prd/TEMPLATE.md).

A new or materially changed PRD stays in `status: draft`. Resolve the essential
decisions, confirm who is responsible if there is doubt, get explicit approval
and record the evidence with `status: approved`. Preserve valid approvals.
Reassess UX/UI, design and specs, and reopen them only with proven material
impact and authorization. Record a pending item when the impact is uncertain.
Update the README and roadmap when affected.

With an approved PRD, use `next-steps` to route to UX/UI or to identify the
following step if the experience is already approved or waived with an approved
justification. Follow the quality rule. Sync only if agent resources change.
