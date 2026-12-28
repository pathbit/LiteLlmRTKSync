---
description: Use cases that trigger shared skills, scripts, and tools.
---

# Commands

In the [usage guide](../INSTRUCTIONS.md), choose the first command by the result
you want. Each use case says which steps come next and what to hand over.

Each `<name>/COMMAND.md` is the entry point of a use case: it states input,
prerequisites, execution, and output. The skill guides decisions; the script runs
the automation; the tool provides the capability. Reference them without copying
their instructions or implementation. Folders show where to read or save files.

- [diagnose](diagnose/COMMAND.md): identify the environment and project.
- [prepare-dev](prepare-dev/COMMAND.md): prepare or repair the machine.
- [install-tools](install-tools/COMMAND.md): check Node/npm,
  install, and validate tools in one flow.
- [update-tools](update-tools/COMMAND.md): update tools.
- [sync](sync/COMMAND.md): maintain the agent pointers.
- [check-agents](check-agents/COMMAND.md): check resources and tests.
- [review-delivery](review-delivery/COMMAND.md): close out documentation and proof.
- [test-browser](test-browser/COMMAND.md): prove a real web flow.
- [roadmap-status](roadmap-status/COMMAND.md): check progress.
- [next-steps](next-steps/COMMAND.md): guide the next useful action.

## Delivery and security flows

- [plan-delivery](plan-delivery/COMMAND.md): gather questions and plan.
- [implement-delivery](implement-delivery/COMMAND.md): carry out the approved plan.
- [validate-delivery](validate-delivery/COMMAND.md): produce proof for each criterion.
- [update-documentation](update-documentation/COMMAND.md): maintain the guides.
- [prepare-security](prepare-security/COMMAND.md): prepare scanners and databases.
- [audit-security](audit-security/COMMAND.md): run and triage the analysis.
- [check-secrets](check-secrets/COMMAND.md): limit the search to secrets.
- [check-dependencies](check-dependencies/COMMAND.md): check packages.

Use `create-command` and the [template](../templates/command/TEMPLATE.md) for new
use cases. For automations, use [run-script](../skills/project/run-script/SKILL.md)
with the script name and its arguments, following the
[guide](../scripts/README.md). Arguments come from the user; `$ARGUMENTS` exists
only when the tool provides it.

Markdown guides the agent; it does not run scripts by itself. Ask the agent to
read it by its path, or use the native shortcut when the tool has discovered it.
Each command has an input and an output; it does not need a matching new skill.
A flow can combine several profiles and procedures without duplicating content.
