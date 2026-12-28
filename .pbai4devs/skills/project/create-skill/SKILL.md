---
name: create-skill
description: Creates or updates shared instructions for a recurring task that has its own decisions.
---

# Create skill

First look for an existing skill or curated reference that covers the task.
Create or update `.pbai4devs/skills/<group>/<name>/SKILL.md`. Use a `name` equal
to the folder name, with lowercase letters, numbers and hyphens. In
`description`, say when to use the skill in a way that sets it apart from
similar options.

Include the expected result, the project decisions and constraints, and the
proof that shows quality. Let the agent choose how to do the work
when there are valid alternatives. Reuse existing rules, scripts and templates.
Link longer references at the point where they are needed.

Follow the quality rule and use `verify-work` to check structure
and relevant behavior. Update the affected guides and entry points.
Generate the indexes with `sync-agents` and run `--check` separately.
Report the exit code, warnings and limits. A pointer proves that the file is
integrated. Actual discovery depends on the client. Present the result
for review, respecting approvals already given.
