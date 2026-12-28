---
name: configure-project
description: Organizes product preparation and, after the approvals, proves the technical setup.
---

# Configure project

Inspect only this repository. To run or repair an existing project, use
`prepare-dev`. If the goal is to understand and document the system in use,
use [document-legacy](../document-legacy/SKILL.md).
While the user is configuring only the agents, keep templates
in `.pbai4devs/templates/`. When configuring the kit, use the clients from the
request or from the state. If there is no selection, ask and apply `--agents`
or `agents` through the CLI. If no answer is available, keep the saved
selection or `none`.
On first use, `--purpose` is optional and only changes the next step that the
CLI suggests.
Check Node and npm, and prepare only the tools the task needs.

## Prepare the product

Take the inventory with `update-documentation`. When the product starts,
reuse decisions and documents. Create or resume
`.pbai4devs/state/configuration/STATE.md` from the template, and agree on where
the PRD, UX/UI, design, roadmap, releases, specs, tasks and supporting
documents live. An installation upgraded from an earlier version keeps using
`.pbai4devs/state/configuracao/ESTADO.md` when that file exists, with the key
names and values that file already uses; never create both.
Build up the READMEs from the [phase templates](../../../templates/README.md).
Record proof of the preparation and route the first pending step with
`next-steps`. The stack is chosen during design.

## Configure the technology

Require an approved PRD, design, spec and plan. UX/UI requires approval or an
approved justification that it does not apply. Preserve existing approvals and
follow the plan. Missing material decisions go back to design.

- Use [diagnose](../../../commands/diagnose/COMMAND.md).
  If the Docker query fails, report **not verified**. If network access is not
  allowed and no Docker context is proven local, use `--no-docker-probe`.
  Fill the gaps with the questions in the [environment template][environment].
- Use `prepare-tools` to prepare tools compatible with the OS and architecture.
  Reuse installations, stack and lockfiles. Apply the
  [required structure][structure] for Makefile, Compose, dockerignore,
  services, health checks, ports and volumes.
  Preserve or configure the `.editorconfig` that the structure requires.
  Configure VS Code when it is adopted and complete the ignore file with the
  stack's patterns. Check that sources, scripts, tests and fixtures can be
  versioned.
- Document versions, structure, commands and the source of the template or
  init. Check the runtime, Compose, infrastructure health and
  `inspect-project --check` with `verify-work`. Record
  `technical_setup: done` only with proof of the required dependencies and
  services. Until then, keep application code out of this step.
  If there is already an application, prove the real flow. If there is none yet,
  keep its build, health and flow pending.

After technical changes, complete `review-delivery`. Sync and run
`--check` only when agent resources change.

[environment]: ../../../templates/local-environment/TEMPLATE.md
[structure]: ../../../rules/local-environment/RULE.md
