---
description: Local analysis of secrets, dependencies, and code patterns.
---

# Audit security

Requires Node.js 24+ and tools prepared with `setup security` in the manager.
The command never installs tools and never sends sources to remote services.

```console
node .pbai4devs/scripts/audit-security/SCRIPT.mjs check
node .pbai4devs/scripts/audit-security/SCRIPT.mjs update-data --ecosystems npm,Go
node .pbai4devs/scripts/audit-security/SCRIPT.mjs run
node .pbai4devs/scripts/audit-security/SCRIPT.mjs run --checks secrets,sast
```

`run` uses a text snapshot without following links. It excludes binaries,
generated directories, and settings that could suppress findings. The report
records the exclusions. `--target` restricts the run to a folder inside the
project; `--include-history` adds the Git history to the secrets check and
requires the target to be the root of that repository. `dist/` and `build/`
folders are also read; a text bundle is not hidden just because it is a build
artifact.
`examples/generated/` is excluded only when a rule in a `.gitignore` identical
to the index blob ignores it and the index holds no paths from the folder.
Global ignore, `info/exclude`, and rules present only in the working tree do not
exclude it. Selecting the folder directly with `--target` also analyzes it.

`update-data` downloads only public OSV databases over HTTPS, without analyzing
or sending the project. The databases stay in the scanner's local cache, with
size, date, and a SHA-256 for local integrity. That hash is not a publisher
signature. Before promotion, it validates ZIP/ZIP64, limits, CRC, and the OSV
JSON records. Updates preserve the previous database if the download or the
promotion fails.

The analyses use Gitleaks, OSV with `--offline`, and Opengrep with local JS/TS
rules. The kit's own rules detect HTTP input in `eval`, shell, and SQL queries,
as well as disabled TLS; they require context triage and do not prove
exploitation. OSV requires local databases for the detected ecosystems. A
missing tool or database, or a parsing error, produces an incomplete state,
never approval.

| Exit code | Meaning |
| --- | --- |
| `0` | Checks completed without findings; non-applicable items are explicit. |
| `1` | Findings to triage. |
| `2` | Invalid, interrupted, or incomplete run. |

Redacted results are in `.agent-tests/security/<execution>/report.json`.
They do not include code, matches, or secret values. Raw JSON and temporary
snapshots are removed. An `--output` destination must be new, ignored by Git,
and under `.agent-tests/`. The `.agent-tests/security/` working folder must also
be ignored. The audit refuses Git redirects and paths that could conflict with
the index; it does not change the Git configuration; it disables `fsmonitor` in
its queries and in the environment given to the scanners.
When it detects that the working folder was swapped, the audit stops the cleanup
and preserves the content it found. Verification and removal are not atomic;
avoid changing that folder during the run.

The snapshot accepts up to 20 thousand files, 10 MiB per file, and 256 MiB in
total. An OSV database can be up to 512 MiB; exceeding the limits makes the run
incomplete. Validation accepts up to one million ZIP entries, 16 MiB per
record, and 2 GiB uncompressed. Narrow `--target` when necessary.
When it finishes, it enumerates the scope again: adding or removing files, or
changing type, mode, or content during the analysis, invalidates the approval.

Scanners do not validate authorization per object or tenant, RLS, or Firebase
Rules. Complete the flow with the [review-security][skill] skill and its
negative tests.

[skill]: ../../skills/security/review-security/SKILL.md
