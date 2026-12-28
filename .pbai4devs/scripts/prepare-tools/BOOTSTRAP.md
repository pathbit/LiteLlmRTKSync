---
description: Node.js recovery through JavaScript without a global installation.
---

# Prepare the runtime

The launcher uses Node.js 18+ to prepare a local Node.js 24+ and npm.
On Windows, it selects a version with the fix for removal in Unicode paths. Use
Node.js LTS 24.13.1+ or 26+. If the bootstrap process itself runs on an
affected version, it can use a compatible runtime from the cache. Otherwise,
update Node with the system package manager.
If Node/npm are completely missing, the agent must install them with the
operating system's package manager before running JavaScript or npx.

With Node available, run at the project root:

```text
node .pbai4devs/scripts/prepare-tools/BOOTSTRAP.mjs --runtime-only
```

`--runtime-only` mode prints `node=<absolute path>` without installing tools.
Without options, it continues with `setup`; it accepts a group or a name.
To prepare the runtime, diagnose, and run a script in sequence, see
[`--execute`](../run-script/README.md). The plan and `--no-install` do not
download the runtime; they do not restrict the effects of the processes that
run.

The flow reuses a healthy runtime or the local cache. If needed, it downloads
Node 24 from `nodejs.org`, verifies SHA-256, and extracts it with the native
`tar`. Windows uses ZIP; macOS/Linux use tar.gz. This flow has no Bash or
PowerShell scripts, permanent PATH change, or global installation.

The probes preserve `NODE_OPTIONS`. When that variable is set, they isolate
their answer from the normal stdout. Asynchronous preloads and a custom npm that
depends on Node internals can still prevent verification.
Ambiguous answers are refused without downloading a runtime;
`--raw` does not isolate the output of preloads.

The cache is in `.pbai4devs/tools/.cache/runtime/`. Failures in download,
integrity, or validation preserve the previous runtime. Files and links outside
the distribution are refused. `tar` must be available on the system.

Browsers, desktop permissions, and FFmpeg depend on the task and are not
installed or enabled by this launcher.

Source: [official Node.js distributions][node].

[node]: https://nodejs.org/dist/latest-v24.x/
