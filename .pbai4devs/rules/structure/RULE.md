---
trigger: always_on
description: Organization, conciseness, and synchronization of shared resources.
---

# Structure

Use the resource's specific skill or `create-resource`. Reuse before you create.
Keep one source per resource, one folder per name, and one main file per type.
Write short instructions; load optional details only when needed.

After you create, change, rename, or remove hub resources, run
`sync-agents` and its `--check`. Register agentic clients in the templates
in `.pbai4devs/templates/clients/`, without treating tools as targets.
Product documents outside the hub follow their own indexes; changing them
does not require syncing the agents. Mirrors contain metadata and pointers.
Mirror only the main `SKILL.md`, `AGENT.md`, `COMMAND.md`, and `RULE.md` files.
Do not replicate templates, scripts, tools, state, tests, docs, or guides.
Repair with `--force` when needed: managed targets may be
overwritten and cleared; preserve the source and native files outside this scope.
Each first-level folder of `.pbai4devs` has a short README about its use.
Each folder created in `docs/`, including required parent folders, has a concise
README about its purpose and audience; preserve existing files.
The `README.md` and `INSTRUCTIONS.md` guides stay only in `.pbai4devs`, without
mirroring.
Automations follow `run-script`: identify the OS, runtimes, and connectors;
reuse installed scripts and tools before you generate code in the conversation.
While you configure the agents, keep the product documents as templates.
Shared tests live next to each script in `tests/`; tests of
AgentDevKit itself live in `tests/`, at the root. In tools, version the sources;
downloads and records live in `<name>/.local/`, cache in `.cache/`, launchers in
`bin/`. Do not duplicate the installer or mirror these resources into the client
tools. Keep derived files local and ignored by the synchronizer. New sources
must remain versionable; check the result with Git.
