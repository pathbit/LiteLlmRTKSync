---
description: Origin and optional local use of agent-desktop.
---

# Agent-desktop

Origin: [official installation](https://agent-browser.dev/desktop/installation).
[TOOL.json](TOOL.json) defines the npm package, the `latest` channel, the
platforms, and the probe.

```console
node .pbai4devs/tools/agent-desktop/SCRIPT.mjs install
node .pbai4devs/tools/agent-desktop/SCRIPT.mjs update
node .pbai4devs/tools/agent-desktop/SCRIPT.mjs run status
```

Use `check` to verify the installation and `run version` to see the version.
The script uses `AGENT_DESKTOP_HOME` in `.local/state`, without changing `HOME`.
The common setup requires Node 24+/npm. Interaction depends on the OS:
[macOS 13+ and permissions](https://agent-browser.dev/desktop/platforms/macos),
[Linux with glibc and an AT-SPI session](https://agent-browser.dev/desktop/platforms/linux),
or a compatible Windows. Installing does not grant permissions or open
applications.
Before acting, read `run skills get desktop` and `run skills get platform`.
