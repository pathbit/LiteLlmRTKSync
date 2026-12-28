---
name: manage-roadmap
description: Reports status and organizes specs and deliveries into releases.
---

# Manage roadmap

Read the project state (`.pbai4devs/state/configuration/STATE.md`) and its
paths. An installation upgraded from an earlier version keeps using
`.pbai4devs/state/configuracao/ESTADO.md` when that file exists; never create
both. When answering a query, do not change files: show preparation, releases,
specs and tasks with dependencies and blockers.
Use `[ ]`, `[-]` and `[x]` according to the evidence; report unknown statuses.
If preparation is only declared, do not mark it as done: report the missing
proof and point to `configure-project` before PRD, UX/UI or design.
Without a roadmap, say that it has not been created yet. Do not mark deliveries
done without proof. A pending task does not prove that implementation or tests
are missing. Do not claim that artifacts or evidence are missing without
checking them; report the gap.
To start a product without proven preparation, point to `configure-project`
before creating a PRD or design. In an existing project, check the evidence and
the intent: use `prepare-dev` to run it locally and preserve existing decisions
and documents when planning the product.
Look at the `clients` and `language` fields of `state/agentdevkit.json`, without
reading the whole file. In roadmap queries, use the saved values without asking
the user to confirm or change them; handle changes only if the user requests
them.

Before changing documents, apply the `update-documentation` inventory.
When planning or updating, use the template only for gaps in the agreed path.
Record goals, priorities, stages, dependencies and pending items for PRD, UX/UI
and design. Keep references and statuses consistent when you approve or revise
documents; do not invent scope, dates or releases. Identify the specs of the
first deliverable by their dependencies and ask about missing decisions.

For a planned release, agree on the name, priorities and dependencies. Use a
lowercase slug without accents, with numbers and hyphens, and the release
template in `<documents.releases>/<slug>/RELEASE.md`. Link specs and tasks,
preserve other items, and mark it done only after all deliveries and checks are
complete. Initial preparation does not require defining a release.

Follow the quality rule and report the files and pending items. Use
`sync-agents` only if agent resources change; changes only to the roadmap,
releases or tasks do not require a sync.
