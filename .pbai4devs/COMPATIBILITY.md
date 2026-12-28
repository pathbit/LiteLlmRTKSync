---
description: Supported clients, what each one discovers on its own, and limits that change the result.
---

# Compatibility

The resources live in `.pbai4devs`; each selected client receives short files
that point to them. A client discovers on its own only what is marked "yes"; in
all other cases, open the file in `.pbai4devs` by its path.

| Client | ID (alias) | Project folder | Skills | Profiles | Commands | Rules |
| --- | --- | --- | --- | --- | --- | --- |
| Codex | `codex` | `.agents/skills`, `.codex` | yes | no: the native subagent is TOML | no | no |
| Claude | `claude` (`claude-code`) | `.claude` | yes | yes | yes | yes: `always_on`; `glob` requires `paths` in `claude.yaml` |
| Cursor | `cursor` | `.cursor` | yes | yes | yes | yes (`.mdc`) |
| Copilot | `copilot` (`vscode`) | `.github` | yes | yes (`.agent.md`) | yes, as a skill for manual use | yes: `always_on` and `glob` in `instructions/` |
| OpenCode V2 | `opencode` | `.opencode` | yes | yes | yes | no |
| Antigravity | `antigravity` | `.agents` | yes | yes | no | yes |
| ZCode | `zcode` | `.zcode` | yes | yes | yes | no |
| Kimi Code | `kimi` (`kimi-code`) | `.kimi-code` | yes | yes | no: requires a plugin | no |
| MiniMax Code | `minimax` | `.minimax` | yes | no | no | no |
| MiMo Code | `mimo` (`xiaomi`) | `.mimocode` | yes | yes | yes | no |
| DeepSeek Harness | `deepseek` | `.dsh` | yes | no | no | no |

## Choose clients

At installation, use `init --agents codex,claude`; later, use `agents`,
`agents add <ids>`, `agents remove <ids>`, or `agents <list>`. `all` selects
every client; `none`, the default, installs only `.pbai4devs` and `AGENTS.md`.
Folder names are not IDs. `update` and `sync` reuse the saved selection, and a
shared folder stays while any selected client needs it.

## Limits that change the result

- Loading the client's short file does not prove that the source was read. When
  a rule or a profile must apply, open the file in `.pbai4devs`.
- `manual` and `model_decision` rules have no proven automatic activation in
  Claude and Copilot: they are left for explicit reading (in Copilot, in
  `.github/rules`).
- Claude: when a skill and a command have the same name (`update-documentation`,
  `document-legacy`, `prepare-dev`, `next-steps`), the slash command runs the
  skill; for the command, open its `COMMAND.md`. In Copilot, the command with
  the same name becomes `/command-<name>`.
- Copilot: the kit writes only to the project's `.github`. `~/.copilot` and
  `.github/copilot/` belong to the user; `.vscode` is optional. Use skills, not
  `.prompt.md`, for invocable routines. To keep the generated files in `.github`
  out of Git, use the [rules below](#copilot-and-git).
- Copilot CLI also reads `.agents/skills`, `.claude/skills`, and
  `.claude/rules`, and Cursor reads skills from other clients' folders: with
  several clients selected, the same resource can arrive through two routes; the
  editor's list shows the repeated names.
- When grouping skills: OpenCode searches up to six levels deep; in Kimi, a
  folder that already has a `SKILL.md` cannot serve as a category; Claude,
  Copilot, MiniMax, ZCode, and DeepSeek use `skills/<name>`, with no
  subfolders.
- The client YAML next to the source (`cursor.yaml`, `claude.yaml`, etc.) takes
  precedence over `trigger`. A team file at the destination is only supplemented
  if its front matter is identical to that YAML (in Copilot, `applyTo` and, if
  present, `description` as quoted literals); a different or ambiguous scope
  blocks synchronization.
- The kit removes a client file only when it can prove that it generated the
  file and that nobody edited it. If the file is in the Git index, the operation
  is blocked; if it was edited, it stays, may remain active, and requires manual
  review.
- A documented format is not proven execution: test discovery, invocation, and
  result in the client before declaring the integration ready. In Copilot CLI,
  if the version offers them, `copilot skill list` and
  `copilot instruction list` at the repository root show what was discovered.

## Copilot and Git

Version the sources in `.pbai4devs`. To keep the Copilot files local, put these
rules in the root `.gitignore`. The rest of `.github` (workflows, Actions,
templates, and `CODEOWNERS`) stays versioned.

```gitignore
/.github/skills/
/.github/agents/
/.github/instructions/
/.github/prompts/
/.github/rules/
/.github/copilot/
/.github/hooks/
/.github/copilot-instructions.md
```

## Migrate legacy folders

For an installation older than `0.0.36` that used only Gemini CLI: preview with
`agentdevkit update --agents antigravity --dry-run`; if you prefer, use the ID
of another client listed by `agentdevkit agents`, or `none`. `update` keeps the
other selected clients; `antigravity-legacy` and `kimi-legacy` become
`antigravity` and `kimi`. The kit reads `.agent`, `.kimi`, and `.gemini` only
to recognize old installations: it removes what it can prove it generated and
preserves the rest, including files that diverge from the Git index.

Official sources for each client: the `sources` field in
`templates/clients/ADAPTERS.json`.
