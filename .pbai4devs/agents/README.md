---
description: Purpose and creation of agent profiles.
---

# Agents

The shared profile uses portable metadata. YAML files next to the source adapt
fields and permissions to each client. The integration uses `templates/clients/`,
outside the instructions distributed to projects.
See [compatibility](../COMPATIBILITY.md) before you promise discovery.

Profiles define role, input, result, tools, and limits. Use
`create-agent` when a task justifies review or specialized delegation.
Each profile uses `<name>/AGENT.md`.

The [reviewer](reviewer/AGENT.md) examines changes without editing them. Each
client receives the format its adapter defines. When an entry is not discovered
automatically, ask for the shared source to be read explicitly.

| Profile | Delivers |
| --- | --- |
| [Planner](planner/AGENT.md) | Questions, scope, and a verifiable plan. |
| [Implementer](implementer/AGENT.md) | Code, tests, and documentation. |
| [Software architect](architect/AGENT.md) | Architecture decisions, contracts, and risks. |
| [Backend specialist](backend-specialist/AGENT.md) | Service implementation and contracts. |
| [Frontend specialist](frontend-specialist/AGENT.md) | Interface implementation and flows. |
| [QA engineer](qa-engineer/AGENT.md) | Test strategy, plus functional and adversarial proof. |
| [Performance analyst](performance-analyst/AGENT.md) | Comparable measurements and bottleneck investigation. |
| [Validator](validator/AGENT.md) | Actual result for each acceptance criterion. |
| [Security auditor](security-auditor/AGENT.md) | Triage and proof of controls. |
| [Documenter](documenter/AGENT.md) | Documents consistent with the delivery. |
| [Reviewer](reviewer/AGENT.md) | Independent opinion on the final state. |

The main agent distributes the context, limits the files of each task,
and gathers the results. A profile does not need to call another one directly:
when the client forbids nested delegation, return the next step to the main agent.
See the [command catalog](../commands/README.md) to learn which flow
calls each role and which results it receives.

Sidecar files limit tools where the format allows it. The planner uses read
access; the validators have a terminal to produce evidence, without editing
sources. Allowing a terminal does not create per-directory isolation. Respect
the environment's permissions and do not treat instructions as a substitute for
a sandbox.
