---
description: Optional local proxy for stable development URLs.
---

# Portless

Origin: [official documentation](https://portless.sh). Apache-2.0; Node 24+.
Configuration and `latest` channel: [TOOL.json](TOOL.json).

```console
node .pbai4devs/tools/portless/SCRIPT.mjs install
node .pbai4devs/tools/portless/SCRIPT.mjs run --help
```

Use the proxy when the task requires it, following the setup the project
defines. Run commands may start services and configure a CA, trust, or hosts;
the adapter's `install` only prepares the CLI. State uses `.local/state/`
through `PORTLESS_STATE_DIR`; OS changes follow the tool's explicit
configuration flow. Use the script with the local binary.

[Common operations and platforms](../README.md).
