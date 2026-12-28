---
description: Installation, update, and execution of local tools.
---

# Prepare tools

The [catalog](../../tools/README.md) is discovered from the `TOOL.json` files.

## First use

Ask the agent for `install-tools`. It follows the
[automatic setup](BOOTSTRAP.md): checks Node/npm, installs the local runtime
when needed, and continues on its own until the tools are validated.
The JavaScript launcher accepts Node 18+ and prepares Node 24+ locally.
Without Node/npm, the agent uses the OS package manager before running the kit.
There is no permanent change to PATH and there are no Bash or PowerShell
scripts.

If Node 24+ with npm is already available, you can also run it directly:

```sh
node .pbai4devs/scripts/prepare-tools/SCRIPT.mjs setup
```

`setup` reuses healthy installations and runs `check` for each tool.
It accepts `base`, a group, or a name; without a selection, it uses `all`.
Incompatibilities in the general selection are reported as not applicable;
asking for one of them by name fails. Installation and verification failures are
reported and return code 1.
A call that the script cannot parse (unknown action, missing name, or an extra
argument) returns code 64 without running anything; through the CLI, `tools`
responds `E_ARGS` with code 2. `run <name>` returns the tool's code.
The `all` selection omits tools with `optIn: true`. Use `setup workflow` to
prepare the optional group, or `install <name>` for one item.
Without a working npm, setup stops before changing the tools.
When you move the hub, preserve its `.local` and `.cache` folders; `setup`
reuses the packages and creates the missing local launchers with relative
imports. If a file with different content occupies the destination, the action
reports the path and preserves the file.

## Individual operations

With a runtime available, run the action directly. If it is missing, use
`node .pbai4devs/scripts/prepare-tools/BOOTSTRAP.mjs --runtime-only`
and reuse the returned path; this mode does not install tools.

At the repository root:

```sh
node .pbai4devs/scripts/prepare-tools/SCRIPT.mjs list
node .pbai4devs/scripts/prepare-tools/SCRIPT.mjs install skills
node .pbai4devs/scripts/prepare-tools/SCRIPT.mjs update base
node .pbai4devs/scripts/prepare-tools/SCRIPT.mjs check all
node .pbai4devs/scripts/prepare-tools/SCRIPT.mjs unlock skills
```

`info <name>` shows configuration and state. `check <name>` probes the existing
installation, and `run <name> [arguments]` calls the tool.
Without an action, help is shown. Each tool has a single `SCRIPT.mjs` entry
point, run with Node on any system.
In the CLI of the installed kit, `plugins install <id>` and `plugins check <id>`
also use this manager, one tool at a time.

`unlock <name>` recovers only a local lock whose PID is proven dead.
Active locks, locks from another host, and locks without verifiable metadata are
preserved. It does not accept groups. A missing lock creates no files.

The common requirement is Node.js 24+ with npm. The manager uses the current
Node. npm packages come from the official registry, with install scripts
disabled. Native scanners use official GitHub assets with a reviewed version and
SHA-256. `update` follows `latest` on npm and the catalog pin for the native
scanners. Both paths check integrity before running.
POSIX binary permissions are applied only to the paths declared in
`executables` in `TOOL.json`, before the probe.
Updates use staging and preserve the previous version if they fail.
Local launchers refuse directories and symbolic files before writing.
Setup validates the CLIs. Browser, desktop permissions, and FFmpeg depend on the
task; setup does not start applications or grant permissions automatically.
In the `security` group, the OSV database is also separate from the CLI. Use the
[prepare-security](../../commands/prepare-security/COMMAND.md) command to guide
installation, explicit data updates, and offline analysis.
