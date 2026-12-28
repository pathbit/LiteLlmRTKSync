---
description: Per-project MCP server configuration and per-client synchronization.
---

# MCP in the project

## Start in the project directory

Open the terminal at the workspace root. If the kit is not yet installed in the
project, run `init` with the version you are going to use for MCP. The CLI
writes the declarations to `.pbai4devs/mcp/servers.json`, even when the
`agentdevkit` executable was installed globally. The file has
`schemaVersion: 1` and a `servers` object indexed by each server ID.
You can also edit this JSON directly.

Use `@latest` when the published version already lists `mcp` in its help. To
reproduce the flow, use the number of a compatible version instead of
`latest`. To try it before publication, pass the path of the candidate tarball
to `npx`. Replace the example path with the file you received.

```console
npx --yes @pathbit/agentdevkit@latest --help
npx --yes --package="/path/agentdevkit-candidate.tgz" -- agentdevkit mcp list
```

With `npx`, add the server and check the plan before synchronizing.

```console
npx --yes @pathbit/agentdevkit@latest mcp add openai-docs --url https://developers.openai.com/mcp
npx --yes @pathbit/agentdevkit@latest mcp list
npx --yes @pathbit/agentdevkit@latest sync --dry-run --json
npx --yes @pathbit/agentdevkit@latest sync
npx --yes @pathbit/agentdevkit@latest sync --check
```

If you already have `agentdevkit` in your `PATH`, you can run the same flow with
`agentdevkit mcp add …`, `agentdevkit mcp list`, and `agentdevkit sync`.
In either mode, `mcp set` replaces the declaration of an existing ID, and
`mcp remove` removes the declaration. Run `sync` after each change you want to
apply, and `sync --check` to see whether anything is pending.
To use `npx` in the following examples, replace `agentdevkit` with
`npx --yes @pathbit/agentdevkit@latest` or with the call that uses your tarball.

## Declare a local or authenticated server

If your project already has a stdio MCP server, put the command and the
arguments after `--`. Use `--from` to import a JSON definition, for example
when replacing the `project-tools` declaration.

```console
agentdevkit mcp add project-tools -- node ./scripts/mcp-server.mjs
agentdevkit mcp list
agentdevkit mcp set project-tools --from ./project-mcp.json
agentdevkit mcp remove openai-docs
agentdevkit sync
agentdevkit sync --check
```

For example, for an HTTP server that uses a token, in a project with Codex
selected, save this definition in `project-mcp.json` with the URL of your
server. Provide `MCP_TOKEN` in the client environment.

```json
{
  "type": "http",
  "url": "https://mcp.example.com/mcp",
  "headers": {
    "Authorization": "Bearer ${MCP_TOKEN}"
  },
  "clients": ["codex"]
}
```

An HTTP declaration uses `type: "http"` with `url`. A stdio declaration uses
`type: "stdio"` with `command` and accepts `args` and `env`. The optional
`clients` field restricts the mapping to the listed IDs among the clients
selected in the project. Run `sync` or `doctor` to check which fields and tool
filters are compatible.

## Work in another workspace

Pass `--target` in each command when the terminal is in another folder. The
`--from` path is relative to the terminal directory, and AgentDevKit options for
a stdio server go before `--`.

```console
agentdevkit mcp list --target "../other-project"
agentdevkit mcp add project-tools --target "../other-project" -- node ./scripts/mcp-server.mjs
agentdevkit sync --target "../other-project"
agentdevkit sync --check --target "../other-project"
```

## Where sync writes

The manifest, the native files, and the synchronization state stay in the chosen
workspace. When Claude Code or OpenCode 2 is installed and accepts registering
the declaration at project scope, the kit can use the native command
`claude mcp add-json --scope project` or `opencode mcp add` in a private
temporary directory. Only verified entries are applied together with the other
workspace changes. If the client is missing, incompatible, or has only a global
command, the kit uses the native project file. `sync --dry-run` and
`sync --check` read the plan without calling the native clients.

Codex reads `.codex/config.toml`, Claude reads `.mcp.json`, and Copilot CLI
reads `.mcp.json` when present, or `.github/mcp.json` in other projects.
Sync reports conflicts if the root file would hide Copilot's own entries or
would prevent applying the declared scope and filters.
VS Code uses `.vscode/mcp.json` for the editor's MCPs, and OpenCode 2 reads
`mcp.servers` in `opencode.json(c)`. Synchronization preserves existing settings
and records the managed entries in `.pbai4devs/mcp/managed.local.json`. The
client decides whether to trust the project and takes care of server startup,
authentication, and MCP calls.

[Compatibility](../COMPATIBILITY.md)
