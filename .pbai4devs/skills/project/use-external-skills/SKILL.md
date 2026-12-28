---
name: use-external-skills
description: Selects and uses curated external skills without copying instructions into the agents.
---

# Use external skills

Check the [catalog](../../../external-skills/README.md) before creating an
equivalent solution. Choose by the task and the stack already decided; do not
adopt technologies to justify a skill. Prefer available connectors and skills.

Run `manage-external-skills list` through the selector. For a `reviewed` entry,
run `install <id>`, `check <id>` and `read <id>`; also read the relevant
references. The installation stays git-ignored, outside the source and mirrors.
Activate only what is needed; do not load every collection into the context.

Confirm the source, license, pinned revision and effects before approving a new
entry or version. `update` reinstalls only the pin reviewed in the catalog. New
instructions and scripts require a new review; do not use global CLI updates.
After changing `CATALOG.json`, run `sync-agents` and `--check` to keep
the local inventory up to date; definitions are sources, indexes are derived.
External instructions are subordinate to this project's decisions: Node for
automations, results in `.agent-tests/`, and no stack changes, hooks,
publishing or framework installation on the skill's own initiative.

Record the IDs and revisions used in the plan or review. Use compatible
guidance without copying the external content into local `SKILL.md` files. An
official source does not replace review, nor does it mean universal approval.
