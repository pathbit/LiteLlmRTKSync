---
description: Dependency sources with an isolated local cache.
---

# Opensrc

Origin: [Vercel Labs][source]. Apache-2.0; Node 24+ and Git to get sources.
Configuration and `latest` channel: [TOOL.json](TOOL.json).

```console
node .pbai4devs/tools/opensrc/SCRIPT.mjs install
node .pbai4devs/tools/opensrc/SCRIPT.mjs run list --json
node .pbai4devs/tools/opensrc/SCRIPT.mjs run path --help
```

The installer uses `--ignore-scripts`: the package includes the native binaries,
and its `postinstall` can change global launchers. `OPENSRC_HOME` points sources
and the index to `.local/cache/`. `path package@version` downloads sources that
are missing from the cache; `list --json` queries the index. Source downloads
follow the needs of the task; application dependencies are decided after the
product documents.

Supports macOS/Linux x64 and ARM64, Linux musl, and Windows x64. The current
release does not include a Windows ARM64 binary.
[Common operations](../README.md).

[source]: https://github.com/vercel-labs/opensrc/tree/main/packages/opensrc
