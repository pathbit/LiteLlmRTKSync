---
description: Generates catalogs and pointers from the shared source.
---

# Sync agents

```sh
node .pbai4devs/scripts/sync-agents/SCRIPT.mjs --check
node .pbai4devs/scripts/sync-agents/SCRIPT.mjs --force
```

`--check` only verifies and shows up to ten conflicting paths. A normal run
updates the resources. `--force` can save a backup in
`.pbai4devs/.local/sync-backup.<id>` before repairing managed paths.
Protected conflicts stay blocked.
Direct sync uses the same journal as the CLI to record the operation and protect
the temporary stage. If something is pending, stop the processes that write to
the project and run `npx @pathbit/agentdevkit recovery --json` at the project
root. Use the project's record and the CLI version that started the operation.
Keep a copy of the current files and compare the changes with the available
backup. After reviewing the pending operation, look up the generation and the ID
again and run
`npx @pathbit/agentdevkit recovery resolve <generation> <id>`.
Then run `npx @pathbit/agentdevkit doctor` and check the plan with
`npx @pathbit/agentdevkit sync --dry-run --json`. An invalid journal requires
reviewing its evidence and blocks resolution.
The script refuses to update or remove a file when it finds more than one
hardlink or cannot verify a valid count. This can block the operation on file
systems that do not provide the count. The check does not prevent concurrent
changes after reading; stop other processes before syncing.
`--check` reports hardlinks and unverified counts on the paths it plans to
change; the situation may change before the changes are applied.
On updates in macOS and Linux, the stage copies the supported native metadata
and verifies the copy before publication. On macOS, ACLs that deny writing,
protection flags, or inconclusive queries block the operation; readable ACLs and
xattrs are preserved when the native verification passes. Removals that would
lose metadata stay blocked. Directory ACLs and concurrent changes after the
verification are not covered.
A path reported after a failure may contain partial data or data from another
origin; preserve it and review it before any recovery.
On macOS, a backup destination with an inherited ACL or an inconclusive query is
refused before the copy. The empty folder is reported for review; the inspection
does not guarantee privacy against concurrent changes and does not cover other
systems.
Git queries disable inherited tracing only in subprocesses, without changing
the user's configuration. Reads may still update file system access metadata.
The [agentic command](../../commands/sync/COMMAND.md) uses the CLI. Run
`sync --dry-run --json`, apply `sync`, and verify with `sync --check`. The
direct script also rebuilds the manifest when the project has a versioned
configuration. In legacy installations, its `--check` uses the existing
manifest.
Compatible native resources can receive a short block with a reference to the
hub. The state stores the hash of the block and allows outside edits. A modified
block stays protected even with `--force`. Human-made links remain opaque. A
subagent of your own at `.zcode/agents/<name>.md` is preserved in full when it
occupies the path the kit would use.
Legacy Gemini CLI installations may have a kit contribution in the TOML
`prompt`. The synchronizer recognizes its format during migration.
Direct sync refuses manifest rows that point to `.gemini`, including in manual
configurations. In old installations, review the plan of `agentdevkit update`
as described in [client migration][migration].
The team's own files stay in the project.

Metadata comes from the source or from the native YAML declared in the manifest.
Rules require a valid `trigger`; `glob` requires `globs`. Native sources must
belong to the catalog; results, caches, and temporary folders do not enter the
indexes.
How Copilot triggers are handled and the conservative migration of old
instructions are described in [Compatibility](../../COMPATIBILITY.md).

`mirrors.conf` defines `agent|folder|layout`, can adjust each type with
`format|folder|type|format`, and can record `discovery|.agents|antigravity`.
`grouped` preserves the tree; `flat` drops the categories; `file` preserves the
categories and uses `name.md`. `mdc`, `instructions`, `prompt`, and
`agent-file` produce the native extensions; `none` disables derivation of the
type on the given route.
With `agents none`, the manifest keeps only the hub catalog and the common
instructions. Without Antigravity in the selection, Codex uses `.agents` only
for skills.
`fallback|target|source|skills` uses the target for each skill whose source
route is blocked. Discovery generates the three Antigravity JSON manifests.
See the reasons and limits in [Compatibility](../../COMPATIBILITY.md).

## Client selection

In a clone with the resource folder versioned, record the selection in
`.pbai4devs/project.json`.

```json
{
  "schemaVersion": 1,
  "language": "pt",
  "clients": ["codex"]
}
```

Run `node .pbai4devs/scripts/sync-agents/SCRIPT.mjs` at the root.
The script reads the clients from the shared file and generates the pointers
with Node and the project's local resources. The selection can be reapplied in a
clean clone, with `--check` to verify and a normal run to apply it.
To change the team's clients, edit the shared file. The new selection removes
obsolete pointers of proven authorship and preserves human-written entry files.

In installations with a local selection, use `agentdevkit agents <list>` to
replace the selection, or `agents add <id>` and `agents remove <id>` to adjust
it. The generated manifest follows these CLI operations. Without
`mirrors.conf`, the synchronizer generates the policy of
`templates/clients/ADAPTERS.json` from the saved selection. A legacy state
without a selection uses `all`. A project with no shared configuration,
manifest, or installed state generates only the common resources.
In old installations, use `agentdevkit update` to review the migration of the
Antigravity manifest or the removal of the legacy Kimi pointers.

Direct sync preserves human-written ignore rules and the Git index. The legacy
block from version 0.0.21 in `.git/info/exclude` can be migrated when there is
proof of authorship and a single worktree. The original stays in
`.git/info/agentdevkit-ignore-migrations/`.
Pointers and artifacts may be visible; check the status before adding files. The
diagnosis reports exposed private files and old blocks in the exclude file that
may still affect other worktrees.
New entry files use the templates; hashes in `state/derived.json` allow updating
generated files and blocks separately, preserving human changes.
A CRLF reference that already matches the expected output can be kept intact,
without a duplicate block or adoption of ownership. If it diverges from a
derived record, the direct check reports the conflict and the API may return
`line-ending-diverged`. Normalization does not authorize overwriting.
`--check` only verifies; it does not change the index. Claude rules that remain
after the client is deselected cause a warning and a check failure, because they
may still be active. Check them before removing them. A link, an error, or a
scan limit also leaves the scope unverified. Possible links in Markdown examples
may cause a conservative warning; the file is not adopted because of that.
Obsolete pointers can be removed when ownership is proven; your own files and
folders, including additional ones inside the same resource, must stay.
The derived state records proven removals to reconcile them in the next
`update`; additional fields already in the state are preserved.

[migration]: ../../COMPATIBILITY.md#migrate-legacy-folders
