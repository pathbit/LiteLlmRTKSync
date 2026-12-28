---
description: Environment questions and base files once the stack is decided.
status: template
---

# Local environment

Fill it in with the existing answers and files. This template does not approve
technology or start the product; copy the base files only during the authorized
technical setup, and replace every parameter before running.

## Initial questions

| Topic | What to clarify |
| --- | --- |
| Goal | New project, develop an existing one, or fix which error? |
| Machine | OS/architecture, Docker/Compose, available resources and restrictions? |
| Application | Language/runtime, versions, package manager, lockfiles and Dockerfile? |
| Services | Database and version, cache, queues, integrations and external services? |
| Access | Desired port, applications/hosts and need for Traefik? |
| Data | Credentials, existing volumes, migrations and data to preserve? |
| Verification | Build/test/lint commands, health and the real flow to prove? |

If the port is unknown, choose a free one after checking for conflicts and
record the decision. Secrets stay out of Git; examples contain only names and
made-up values. Images and versions follow the stack decisions.

## Base files

- [Compose](compose.local.yml.template): copy it to
  `infra/compose/compose.local.yml`;
  set the image/build, port, healthcheck and the required services.
- [Makefile](Makefile.template): copy it to `Makefile`; configure the stack's
  build/test/lint/health commands, preserving existing targets.
- [Dockerignore](dockerignore.template): copy it to `.dockerignore` and adapt it
  to the build context; keep the code, fixtures and manifests you need.

The [environment rule](../../rules/local-environment/RULE.md) defines the
required structure and the safe use of Docker/Traefik. None of these templates
replaces a real Dockerfile or verifies the product without a build and a run.

The Makefile uses [`up --wait`][up]
to wait for health. Compose uses
[required variables][variables]
to prevent runs with essential parameters missing.

[up]: https://docs.docker.com/reference/cli/docker/compose/up/
[variables]: https://docs.docker.com/reference/compose-file/interpolation/
