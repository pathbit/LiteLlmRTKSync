---
trigger: always_on
description: Minimum structure and local environment for projects with Docker Compose.
---

# Local environment

In the technical setup of new projects, keep `.pbai4devs/` and generate only
the selected clients. Configure `.vscode/` when that editor is adopted.
For the application, create `src/`, `tests/`, and
`infra/compose/compose.local.yml`. These files are required: `.gitignore`,
`.gitattributes`, `.editorconfig`, `.dockerignore`, `Makefile`, and
`README.md`; `scripts/` is optional, for application automations. In existing
projects, keep the organization until standardization is authorized, and follow
the commands of the stack in use.

Use Docker Compose in new projects and in existing ones that already use it.
Clarify services and versions,
databases, cache, queues, integrations, resources, secrets, ports, and existing
data. Ask for the entry port; if the user does not know, choose a free one and
record it. Publish only what is needed on localhost, with healthchecks and
explicit persistence. Preserve volumes; do not run `down -v` routinely.

Traefik is optional, for sharing the entry port among applications with
different hosts. Use file configuration or a restricted proxy for discovery;
do not expose the dashboard or unrestricted access to the Docker socket.

When the Makefile is part of the technical setup, it must offer
`help`, `doctor`, `setup`, `up`, `down`, `logs`,
`test`, `lint`, and `build`, with the real commands of the stack. Steps not yet
defined must fail with a useful message; do not simulate success. Document the
commands, dependencies, and URL/port in the README; validate health and the
Compose configuration when applicable.
Before there is an application, validate the runtime, Compose, and the required
infrastructure services. Build, health, and flows of an application that does
not exist yet stay pending; do not write business code to simulate that proof. If
a required dependency is unavailable, keep the configuration
pending and record the blocker. After implementation, prove the application.

Use the [environment template](../../templates/local-environment/TEMPLATE.md) for
questions and base files. Application versions follow the project's decisions;
updating local tools does not update databases or stack dependencies.
