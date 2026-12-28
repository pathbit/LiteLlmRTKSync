---
description: Origin and local use of agent-browser.
---

# Agent-browser

Origin: [official installation](https://agent-browser.dev/installation).
[TOOL.json](TOOL.json) defines the npm package, the `latest` channel, the
platforms, and the probe.
The `executables` field declares the binaries that get execute permission during
POSIX setup, without enabling the package's install scripts.

```console
node .pbai4devs/tools/agent-browser/SCRIPT.mjs install
node .pbai4devs/tools/agent-browser/SCRIPT.mjs update
node .pbai4devs/tools/agent-browser/SCRIPT.mjs run --version
```

Use `check` to verify the installation and `info` to see its configuration.
Setup requires Node 24+/npm. Use an existing Chrome/Chromium through
`run --executable-path <path> ...`; the script does not download a browser.
The launcher published for Windows ARM64 may use the x64 binary under
emulation.
Before automating, read `run skills get core` from the installed version.
Packages and installation records stay in `.local/`; the CLI's own state may use
`~/.agent-browser`, per the
[official configuration](https://agent-browser.dev/configuration). The script
does not change `HOME`. Tests use their own session and close it when they
finish.

If the browser refuses the session name because of the Unix socket length, set
`AGENT_BROWSER_SOCKET_DIR` to a private directory with a short path. This may be
needed when running tests in a deeply nested temporary folder on macOS.
