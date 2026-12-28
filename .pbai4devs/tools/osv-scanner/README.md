---
description: Reviewed local installation of osv-scanner.
---

# osv-scanner

Compares dependencies with vulnerability databases downloaded beforehand.

Reviewed version: **2.7.1**. License: [Apache-2.0](https://github.com/google/osv-scanner/blob/v2.7.1/LICENSE).
Downloads come from the [official release](https://github.com/google/osv-scanner/releases/tag/v2.7.1);
each platform has a SHA-256 pinned in `TOOL.json`.

`SCRIPT.mjs install` downloads and verifies the executable. `update` applies the
reviewed catalog version; it does not select `latest` without review. `check`
verifies integrity and version without network; `run` preserves the arguments
and the exit code.
Use `node .pbai4devs/tools/osv-scanner/SCRIPT.mjs <action>`.

Use `--offline` to prevent queries during the scan. Updating the databases is a
separate operation; a missing database does not mean there are no
vulnerabilities.

Binaries, caches, and results stay local and ignored. The CLI requires no
account or payment. See the [manager](../../scripts/prepare-tools/README.md).
