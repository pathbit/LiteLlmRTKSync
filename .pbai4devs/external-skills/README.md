---
description: Reviewed catalog and local copies of external skills.
---

# External skills

[CATALOG.json](CATALOG.json) records the origin, immutable commit, file, name,
license, purpose, and local review. `reviewed` means the entry was curated for
the described use. The user's instructions and the project rules take
precedence.
`candidate` entries are available for consultation and for evaluating their
origin.

Use the [manager](../scripts/manage-external-skills/README.md) to list,
discover, install, check, or read an entry. First install the `skills` CLI with
the tool manager. Node.js 24+ is the common runtime.
In the CLI, `agentdevkit plugins list` and `plugins info <id>` show origin,
license, and review status. The manager explains how to set up a reviewed entry.

Full copies stay in `.local/<id>/`, with the references and licenses that the
source includes. The official CLI downloads and copies them; no skill is
mirrored into `.pbai4devs/skills/`, client folders, or global directories.
Only the catalog, the guides, and the kit's own automations are versioned.
`licenseSource` points to the license statement in the same commit, even when
it sits at the repository root and does not come with the skill folder.

Updates require reviewing and recording a new SHA in the catalog. Reading a
skill does not run its instructions: apply it only to the relevant task.
Evidence stays in `.agent-tests/`; publishing, global installation, and external
flows that change the project depend on a matching request. Spec Kit and
OpenSpec follow their own flows and are not started by this catalog.

The notes of each entry record dependencies and additional remote content.
The pin freezes the copied files; rules fetched later from `main` need a new
read before use.

## Local security

OpenAI Security Best Practices, OpenAI Security Threat Model, and GitHub
Security Review have reviewed entries for local reading. The catalog records
their limits: do not treat old watchlists as a current database, and do not
include secrets in reports. The kit flow uses local scanners and requires no
external account.
Trail of Bits Differential Review is a CC-BY-SA-4.0 candidate reference;
preserve attribution and license, and do not copy its content into MIT files.

See the [curation and adoption criteria][security].

## Other sources and flows

| Source | Use |
| --- | --- |
| [Vercel](https://vercel.com/docs/agent-resources/skills), [skills CLI](https://github.com/vercel-labs/skills) | Discovery and download with the already prepared CLI. |
| [Cloudflare](https://github.com/cloudflare/skills), [skills APIs](https://developers.cloudflare.com/agents/tools/skills/) | The local catalog and the runtime APIs are distinct resources. |
| [Microsoft](https://github.com/microsoft/skills), [Anthropic](https://github.com/anthropics/skills), [OpenAI](https://github.com/openai/skills) | References by task; check the license and dependencies of each folder. |
| [Oracle](https://github.com/oracle/skills) | Candidates for database and Graal; use depends on the stack. |
| [Tech Leads Club](https://github.com/tech-leads-club/agent-skills) | Community source; review the license and evidence destinations. |
| [Spec Kit](https://github.github.com/spec-kit/), [code](https://github.com/github/spec-kit) | Borrow phases, artifacts, and convergence; the Python/uv CLI stays outside the adopted Node runtime. |
| [OpenSpec](https://openspec.dev/), [code](https://github.com/Fission-AI/OpenSpec) | Its own proposal/design/tasks/verify flow; `init` requires an explicit decision because it changes the project. |
| [Dotcontext](https://github.com/vinilana/dotcontext), formerly [AI Coders Context](https://www.npmjs.com/package/@ai-coders/context) | Evaluate the PREVC flow and `.context` manually; the CLI, MCP, harness, and optional hooks can change destinations. |

The reviewed entries from Microsoft, Anthropic, and OpenAI are identified in the
catalog. Vercel Writing Guidelines should contribute only compatible editorial
principles: its MDX/TypeScript standards and agent attribution do not replace
the local Markdown, Node, and Git authorship standards.

[security]: https://github.com/pathbit/AgentDevKit/blob/main/docs/guides/security-references.md
