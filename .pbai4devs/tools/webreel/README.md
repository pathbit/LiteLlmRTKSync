---
description: Validation of recording scripts and local browser recordings.
---

# Webreel

Origin: [official documentation](https://webreel.dev). Apache-2.0; Node 24+.
Configuration and `latest` channel: [TOOL.json](TOOL.json).

```console
node .pbai4devs/tools/webreel/SCRIPT.mjs install
node .pbai4devs/tools/webreel/SCRIPT.mjs run validate -c script.json
node .pbai4devs/tools/webreel/SCRIPT.mjs run record --dry-run -c script.json
```

To record, point `CHROME_HEADLESS_PATH`, `CHROME_PATH`, and `FFMPEG_PATH` to
existing executables; without the overrides the CLI downloads into `~/.webreel`.
`validate`, `record --dry-run`, and the probes do not need these downloads.
Save videos, frames, and screenshots in `.agent-tests/`; version the recording
scripts.

Adapter: macOS x64/ARM64, Linux x64, and Windows x64. Other architectures
require compatible executables by override and validation before extending
[TOOL.json](TOOL.json). [Common operations](../README.md).
