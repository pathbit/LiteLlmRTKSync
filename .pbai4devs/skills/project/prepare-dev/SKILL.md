---
name: prepare-dev
description: Gets an existing project running on the machine or repairs its environment, following the current stack and commands.
---

# Prepare development

Inspect only this repository. Reuse the current result of
[diagnose](../../../commands/diagnose/COMMAND.md) or run the check.
Check the README, hidden files, manifests, lockfiles, Makefile, Compose,
Dockerfiles, configuration examples, CI and connectors. Identify the real
command and what the flow requires. If the Docker query fails, report
**not verified**. If network access is not allowed and no Docker context is
proven local, run the diagnostic script with `--no-docker-probe`.
The bootstrap runs its own diagnosis before it hands off.

Handle client selection only if the request involves installing or configuring
the kit. Gather questions about the error, goal,
services, credentials, versions, port and data to preserve.
Use the [environment template](../../../templates/local-environment/TEMPLATE.md)
for the gaps.

Make authorized repairs in the environment. Preserve the product, stack and
documents. Changes to functionality, architecture, stack versions or data
require their own decision.
For kit tools the task needs, use `setup <selection>`, as described in
[tool preparation](../../../commands/install-tools/COMMAND.md).
Follow the stack's lockfiles and commands to prepare the services. If the
project already uses Compose, follow the
[environment rule](../../../rules/local-environment/RULE.md).
Adapt templates when the authorized repair requires it, and preserve databases,
volumes and secrets.

Validate configuration, build, health, agreed migrations and relevant tests.
Use `verify-work` for the real flow when there is an application. Report
the commands to start and stop, the URL or port, the evidence and pending items.
Save results in `.agent-tests/`. Update affected documentation and sync
if agent resources change. New features follow the spec workflow.
