---
name: create-ux-ui
description: Defines journeys and criteria for experience and interface, or documents that UX/UI does not apply.
---

# Create UX/UI

Check the preparation and its evidence in
`.pbai4devs/state/configuration/STATE.md`, and that the PRD is approved with
evidence. An installation upgraded from an earlier version keeps using
`.pbai4devs/state/configuracao/ESTADO.md` when that file exists; never create
both. If there are gaps, route the first one to `configure-project` or
`create-prd` before writing. Reuse existing documents with
`update-documentation`.

Gather questions about users, journeys, interfaces, accessibility,
platforms, states, references and how to validate the experience. Fill
gaps in `documents.ux_ui` with the
[template](../../../templates/ux-ui/TEMPLATE.md)
and link the PRD. If the interface seems out of scope, confirm with the user
and record the reason. Distinguish what exists in the project from the template
content.

A new or materially changed document stays in `status: draft`.
Resolve essential decisions, get explicit approval and record the evidence with
`status: approved` or `status: not-applicable`, according to the decision.
Preserve valid approvals. Assess dependent design and specs, and reopen them
only with proven material impact and authorization. When in doubt, record a
pending item. Update the roadmap, README and affected documents according to the
impact.

After approval, route the pending step with `next-steps`. Follow the
quality rule. Sync only if agent resources change.
