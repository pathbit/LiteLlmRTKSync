---
name: create-command
description: Creates or updates shared commands and their pointers.
---

# Create command

Treat commands as use case entry points. Create or update
`.pbai4devs/commands/<name>/COMMAND.md` from the
[template](../../../templates/command/TEMPLATE.md): adjust the description and
H1, remove `status: template`, and define input, defaults, prerequisites,
execution and output. Before running, gather the questions that would change
these contracts.

Reuse skills for decisions and profiles for responsibilities. State
who receives the output, with what proof and under what condition. Give the
names and arguments of the `.mjs` scripts and use `run-script` with
Node.js 24+.
The direct selector does not require npm by itself; check the prerequisites of
the bootstrap and of the target script separately.
Reference the tools and folders needed; do not copy code, binaries or
instructions. Check the contracts of the referenced scripts and skills before
restricting arguments; do not claim rejections that have not been verified.
Check the complete output, including runner messages, `stdout`, `stderr`,
the exit code and the effect of `--raw`; do not describe only the script output
as if it were the command's whole output. `--raw` and `--plan` before the target
are runner options; after the target, they are script arguments. `--plan` does
not run the target. Document this distinction without forbidding valid options;
do not generalize about the error channel beyond what was verified. Preserve
arguments and documents.

In Copilot, check the command skill in `.github/skills/<name>/SKILL.md`.
It contains metadata, a title and the link to the source. The kit generates the
manifest. Do not promise automatic import or execution through Markdown.

Update the index and guide, follow the structure and quality rules, and finish
with `sync-agents`, including after renaming or removing commands. Check the
arguments and discovery; say when the source has to be read explicitly.
