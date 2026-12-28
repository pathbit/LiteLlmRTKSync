---
name: implement-spec
description: Delivers an increment with an approved spec and plan, and gathers proof for each acceptance criterion.
---

# Implement spec

Use the spec, the approved plan and the documents configured in
`.pbai4devs/state/configuration/STATE.md`. An installation upgraded from an
earlier version keeps using `.pbai4devs/state/configuracao/ESTADO.md` when that
file exists; never create both. Check the affected tests, the links and the
approvals of the PRD, design, UX/UI and spec. UX/UI can be waived with an
approved justification. Use [gather-spec-context][context] if you can run
commands. If the collection is incomplete, check the sources directly.
Resolve the first pending item reported by [next-steps][next].

Reuse proven decisions. If the plan is missing or changes materially, bring the
user the open decisions, the risks, the scope and the proof for each acceptance
criterion. Apply the plan after approval and record the approval in the roadmap.
With approvals up to date, complete [configure-project][configure] and run
[check-configuration][check] before the first code patch.
Proceed only with exit code 0, a valid state and the mandatory infrastructure
proof checked.

Implement within scope, using the project's conventions and tests.
Check the staged and unstaged diff and preserve the index and existing edits
under the [Git rule][git]. Resolve overlapping responsibilities before editing.
Use the [tasks template][tasks] in
`<documents.tasks>/<spec-slug>/TASKS.md` and link the spec, release,
dependencies, acceptance criteria and proof. Consult domain skills or
`use-external-skills` when the decision requires it, recording the sources used.
When delegation is authorized, assign clear files and proof and confirm the
integrated diff.

Deliver the diff, evidence and pending items to the responsible agent. Use
[verify-work][proofs] to prove the acceptance criteria and
`update-documentation` for the affected facts. Update tasks, roadmap and
release. Sync if you changed agent resources. If you lead the delivery, send it
to [validate-delivery][validate] and independent review. Checkpoints,
integration, push and publication follow the project's authorization and gates.

[context]: ../../../scripts/gather-spec-context/README.md
[next]: ../../project/next-steps/SKILL.md
[configure]: ../../project/configure-project/SKILL.md
[check]: ../../../scripts/check-configuration/README.md
[git]: ../../../rules/git/RULE.md
[tasks]: ../../../templates/tasks/TEMPLATE.md
[proofs]: ../../project/verify-work/SKILL.md
[validate]: ../../../commands/validate-delivery/COMMAND.md
