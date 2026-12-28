---
description: Setup of the local dotcontext MCP server and explicit per-client connection.
---

# Dotcontext MCP

The plugin installs [`@dotcontext/mcp`, from Vinicius Lana's project][source],
under the [MIT license][license]. The `dotcontext-mcp` binary uses `--help` for
the installation check. The server works over stdio when the client starts it
with `serve`.

```console
npx @pathbit/agentdevkit plugins install dotcontext-mcp
npx @pathbit/agentdevkit plugins check dotcontext-mcp
```

Installation requires explicit selection. Connecting the server requires a
separate action in the chosen client. The steps above only prepare the package
and the kit's local launcher. Enabling hooks is an operation of dotcontext
itself. The license of the distribution carries the AI Coders Academy
copyright notice.

## Connect over stdio

Use the `.pbai4devs/tools/bin/dotcontext-mcp.mjs` launcher directly as the
server process. This way, stdin and stdout carry the MCP messages. Pass the
project root in `--repo-path` so that the server works on the given target, even
when the client starts the process in another directory.

Choose a client and add the entry to the existing file, preserving the other
servers and settings. Replace `/project` and `/path/node` with the absolute
paths of the project and of Node 24+ on your machine.

| Client | File and entry key |
| --- | --- |
| [Claude Code][claude] | `.mcp.json` at the root, under `mcpServers.dotcontext`. |
| [Cursor][cursor] | `.cursor/mcp.json`, under `mcpServers.dotcontext`. |
| [VS Code][vscode] | `.vscode/mcp.json`, under `servers.dotcontext`. |

For these clients, use the following fields in the `dotcontext` entry.

```json
{
  "type": "stdio",
  "command": "/path/node",
  "args": [
    "/project/.pbai4devs/tools/bin/dotcontext-mcp.mjs",
    "serve",
    "--repo-path",
    "/project"
  ]
}
```

In [Codex][codex], add the table to `.codex/config.toml` in the trusted project.

```toml
[mcp_servers.dotcontext]
command = "/path/node"
args = [
  "/project/.pbai4devs/tools/bin/dotcontext-mcp.mjs",
  "serve",
  "--repo-path",
  "/project",
]
```

Confirm in the client that the server appears as connected and that the context
and PREVC flow tools are visible, including `workflow-init` and
`workflow-status`. The explicit `context init` action of dotcontext creates the
project scaffold and may add instructions and ignore rules.
MCP actions follow the [dotcontext contract][source].

[Tools](../README.md)

[source]: https://github.com/vinilana/dotcontext#mcp-server-setup
[license]: https://github.com/vinilana/dotcontext/blob/3a2733eba50cb13cf4913eb08de4e879e2cb5e23/LICENSE
[claude]: https://code.claude.com/docs/en/mcp
[cursor]: https://cursor.com/docs/mcp
[vscode]: https://code.visualstudio.com/docs/agent-customization/mcp-servers
[codex]: https://developers.openai.com/codex/mcp
