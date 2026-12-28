---
name: next-steps
description: Identifies the current state and guides the next useful action in the project.
---

# Next steps

Read the request, the saved state and the existing documents. Use the language
requested in `AGENTS.md`. Without that instruction, look at the `language` field
at the start of `.pbai4devs/state/agentdevkit.json`, without reading the whole
file, or use Portuguese.
If the CLI is available, run `agentdevkit next --target . --json`.
For a product or feature, add `--intent product`; to prepare to run an
existing project, use `--intent run`. To document what already exists, use
`--intent document` and route to
[document-legacy](../document-legacy/SKILL.md). Treat the response as
guidance and check the documents and evidence. If the command fails, is not
available or is not allowed, report the gap and inspect the files.
For product work, check `.pbai4devs/state/configuration/STATE.md` and the
evidence: if preparation is pending, route to `configure-project` before the
PRD; if it is not proven, ask for the necessary confirmation. An installation
upgraded from an earlier version keeps using
`.pbai4devs/state/configuracao/ESTADO.md` when that file exists; never create
both. Preserve existing documents and decisions. To run an existing project,
use `prepare-dev`.
When `next` points to external references, run `next --integrations`
with the same intent. Use only the relevant artifacts as input, and
check approvals in the source that the project adopted.

When you finish a step, highlight the result, pending items or blockers, and
the next action with its command or skill, in the format of the
[next-steps rule](../../../rules/next-steps/RULE.md).
Ask only the questions that block progress.
Continue work that is already authorized; do not restart completed phases or
present assumptions as approvals.

A new project follows preparation → PRD → UX → design (architecture and
technology) → roadmap → approved spec → approved plan → technical setup →
implementation → review. UX can be marked not applicable, with an
approved justification.
An existing project starts from its current evidence;
installing the kit does not authorize recreating documents or replacing
decisions.
If nothing is pending in the scope, say so clearly.
