---
description: Reviewed local installation of opengrep.
---

# opengrep

Runs SAST rules stored in the project.

Reviewed version: **1.33.1**. License: [LGPL-2.1](https://github.com/opengrep/opengrep/blob/v1.33.1/LICENSE).
Downloads come from the [official release](https://github.com/opengrep/opengrep/releases/tag/v1.33.1);
each platform has a SHA-256 pinned in `TOOL.json`.

`SCRIPT.mjs install` downloads and verifies the executable. `update` applies the
reviewed catalog version; it does not select `latest` without review. `check`
verifies integrity and version without network; `run` preserves the arguments
and the exit code.
Use `node .pbai4devs/tools/opengrep/SCRIPT.mjs <action>`.

Use `--config` with local rules and `--disable-version-check`. Do not use `auto`
or rule URLs in local mode.

Binaries, caches, and results stay local and ignored. The CLI requires no
account or payment. See the [manager](../../scripts/prepare-tools/README.md).
