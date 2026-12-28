---
name: create-spec
description: Works with the user to define an increment's scope and verifiable criteria for approval.
---

# Create spec

Check the preparation evidence in `.pbai4devs/state/configuration/STATE.md`.
An installation upgraded from an earlier version keeps using
`.pbai4devs/state/configuracao/ESTADO.md` when that file exists; never create
both. PRD and design require approval. UX/UI requires approval or an approved
justification that it does not apply. Before creating or changing the spec, run:

```sh
node .pbai4devs/scripts/check-configuration/SCRIPT.mjs --preparation
```

The command must pass, and the evidence and decisions must be valid for the
increment. If a verification or approval is missing, point to the first pending
step with `next-steps` and stop writing, drafts included.

Use `update-documentation` to reuse what exists. Gather questions about the
name (up to 50 characters), goal, requirements, limits and dependencies, with
predecessors and their status or “None”. Check the increment in the roadmap and
use `manage-roadmap` if it is missing. Agree on the update if the slug already
exists.

Fill in the [spec template](../../../templates/spec/TEMPLATE.md) in
`<documents.specs>/<slug>/SPEC.md`, with the name in the H1 and a lowercase
slug without accents, where numbers and hyphens are allowed. Link the PRD,
UX/UI, design, roadmap and external references. State pending items, items that
do not apply and affected documents. For each acceptance criterion, record the
ID (such as AC-001), prerequisite, data, method or command, assertion and path
of the proof in `.agent-tests/<spec>/<execution>/`.
Check the relative links and mark the commands that are still only proposed.

A new or materially changed spec stays in `status: draft`. Resolve essential
questions and get explicit approval before recording `status: approved` and the
evidence. Keep a valid approval if the change is immaterial. After approval,
agree on the release if needed and update its links, dependencies and status,
preserving other items. Update the affected indexes and route the approved
increment to [plan-delivery](../../../commands/plan-delivery/COMMAND.md).
