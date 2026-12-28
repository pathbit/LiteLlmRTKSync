---
description: Local Bash execution in a virtual environment.
---

# Just Bash

Origin: [Vercel Labs][source]. Apache-2.0; Node 24+.
Configuration and `latest` channel: [TOOL.json](TOOL.json).

```console
node .pbai4devs/tools/just-bash/SCRIPT.mjs install
node .pbai4devs/tools/just-bash/SCRIPT.mjs run -c 'printf "ok\n"' --json
```

`--root <folder>` reads files from disk and blocks writes by default.
`--allow-write` enables writes to an in-memory OverlayFS, discarded at the end;
host files are preserved.
Use this CLI for compatible shell tasks; verify applications with their real
tests and runtimes. Packages stay in `.local/`.

[Common operations and platforms](../README.md).

[source]: https://github.com/vercel-labs/just-bash/tree/main/packages/just-bash
