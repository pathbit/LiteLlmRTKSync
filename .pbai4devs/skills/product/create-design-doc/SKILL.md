---
name: create-design-doc
description: Defines the product's architecture and technology with the user and records the decision for approval.
---

# Create technical design

Check the preparation and its evidence in
`.pbai4devs/state/configuration/STATE.md`. An installation upgraded from an
earlier version keeps using `.pbai4devs/state/configuracao/ESTADO.md` when that
file exists; never create both. Also check that the PRD is approved, and that
UX/UI is approved or not applicable with an approved justification. If there are
gaps, route the first one with `next-steps` before writing.
Use `update-documentation` to reuse what exists.

Gather questions about architecture, technology, components, integrations, data,
non-functional requirements, security, tests, deployment, options and risks.
Use `use-external-skills` for relevant references. Record decisions
and pending items in `documents.design` with the
[template](../../../templates/design/TEMPLATE.md), with links to the PRD and
UX/UI. Installing the stack is left for the technical setup.

A new or materially changed document stays in `status: draft`.
Resolve the essential decisions and record `status: approved` with evidence only
after explicit approval. Preserve valid approvals. Assess affected specs
and reopen them only with proven material impact and authorization. When in
doubt, record a pending item. Update the README, roadmap and relevant ADRs.

After approval, use `next-steps` to route the planning of the increments before
the specs. Follow the quality rule. Sync only if agent resources change.
