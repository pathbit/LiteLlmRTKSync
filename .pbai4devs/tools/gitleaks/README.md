---
description: Reviewed local installation of gitleaks.
---

# gitleaks

Looks for secrets in files and in Git history.

Reviewed version: **8.30.1**. License: [MIT](https://github.com/gitleaks/gitleaks/blob/v8.30.1/LICENSE).
Downloads come from the [official release](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1);
each platform has a SHA-256 pinned in `TOOL.json`.

`SCRIPT.mjs install` downloads and verifies the executable. `update` applies the
reviewed catalog version; it does not select `latest` without review. `check`
verifies integrity and version without network; `run` preserves the arguments
and the exit code.
Use `node .pbai4devs/tools/gitleaks/SCRIPT.mjs <action>`.

Use the kit's security commands to get redacted output. Results require triage;
revoking real credentials is still necessary.

Binaries, caches, and results stay local and ignored. The CLI requires no
account or payment. See the [manager](../../scripts/prepare-tools/README.md).
