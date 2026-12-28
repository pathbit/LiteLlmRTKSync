---
description: Delta validation and archiving with the OpenSpec CLI.
---

# OpenSpec

The plugin installs the [OpenSpec CLI, from Fission AI][source], under the
[MIT license][license]. The installer gets `@fission-ai/openspec` and checks the
`openspec` binary with `--version`. Installation requires explicit selection.

At the root of a project that has AgentDevKit installed:

```console
npx @pathbit/agentdevkit plugins install openspec
npx @pathbit/agentdevkit plugins check openspec
```

In a project with a completed OpenSpec change, replace `my-change` with the ID
of the change and review the delta before running the archive.

```console
node .pbai4devs/tools/bin/openspec.mjs validate my-change --type change --strict
node .pbai4devs/tools/bin/openspec.mjs archive my-change --yes
```

Archiving applies the approved deltas to the current specs and moves the change
to `openspec/changes/archive/`. `--yes` confirms the write without a prompt.
To adopt OpenSpec in a new project, choose and run its setup flow separately.
The plugin leaves the OpenSpec configuration up to the project.

[CLI documentation][cli] · [Tools](../README.md)

[source]: https://github.com/Fission-AI/OpenSpec
[license]: https://github.com/Fission-AI/OpenSpec/blob/v2.1.1/LICENSE
[cli]: https://github.com/Fission-AI/OpenSpec/blob/v2.1.1/docs-lab/reference/cli.md
