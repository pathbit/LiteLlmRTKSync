---
description: Security with local scanners, triage and proof of controls.
---

# Local security

The kit installation includes security skills, rules, commands and profiles.
The scanners are prepared by an explicit action; instruction files do not start
audits, services or background downloads.

## How the components work together

The [audit-security][audit] command organizes the work. The
[review skill][review] defines how to analyze, and the [auditor][auditor] does
the contextual triage. The script runs tools and produces evidence; the
[rules][rules] guide every step. See the [command catalog](../../commands/README.md).

| Tool | Question it helps answer |
| --- | --- |
| [Gitleaks][gitleaks] | Are there signs of secrets in the analyzed files? |
| [OSV-Scanner][osv] | Does the local database know of flaws in the dependency versions? |
| [Opengrep][opengrep] | Does the code match the patterns of the local rules? |

The tools run locally and require no account or subscription.
Reviewed versions and their sources are in the `TOOL.json` files. Public
downloads of binaries and databases are separate from the analysis. The AI
client or model keeps its own policy; do not put secret values in the
conversation context.

## Prepare and run

Use Node.js 24+ and the authorized project. The
[prepare-security][prepare] flow installs the scanners and checks that they work:

```console
node .pbai4devs/scripts/prepare-tools/SCRIPT.mjs setup security
```

For dependencies, download the database of the ecosystems actually used. Example
for npm; replace it with `Go` or the supported selection that matches the
project:

```console
node .pbai4devs/scripts/audit-security/SCRIPT.mjs update-data --ecosystems npm
node .pbai4devs/scripts/audit-security/SCRIPT.mjs check
node .pbai4devs/scripts/audit-security/SCRIPT.mjs run
```

`run` uses the three checks: `secrets`, `dependencies` and `sast`. To narrow it,
use [check-secrets][secrets] or [check-dependencies][dependencies].
The analysis uses local data; a missing database does not authorize sending the
project to an API. In the report, check the tool version, the database and the
scope actually read.

## What still needs proof

The [article on recurring failures][article] motivates the topics below. The
checks depend on the architecture and do not amount to certification.

| Topic | Proof needed in the project |
| --- | --- |
| Server-side authorization | The API, called directly, refuses visitors and insufficient roles. |
| Access by identifier | User A cannot read or change B's resource. |
| Data isolation | Policies/RLS or Security Rules restrict access. |
| Secrets | Private credentials do not reach sources, bundles or logs. |
| Inputs and abuse | Tests of validation, output, upload and flow limits. |

RLS is a PostgreSQL control used by Supabase; Firebase has Security Rules.
Privileged SDKs can bypass these controls and need server-side authorization.
Hiding an administrator button does not protect the API.

Use [review-authorization][authorization] with distinct synthetic identities,
negative tests and local data. For inputs, prefer parameterized queries,
context-specific output encoding and upload limits; generic sanitization does
not solve every case. Test the interface in a browser when there is one.
Without a runnable application, record this proof as **not verified**.

## Interpret and fix

The runner returns `0` with no findings, `1` with findings and `2` on a failure
or an incomplete check. Read the status of each check: “not applicable” and
“not run” do not mean passed. Local rules and supported formats limit coverage.

The report is in `.agent-tests/security/<execution>/report.json`, without secret
values. The auditor separates suspicions, confirmed failures and false
positives. Use [model-threats][threats] for new flows and
[fix-vulnerability][fix] to repair the cause with a regression test.
A real exposed credential must be revoked by whoever is responsible for it; do
not test it against external services. Close the delivery with an
[independent review][gate].

[Skills](../README.md) · [Tools](../../tools/README.md)

[audit]: ../../commands/audit-security/COMMAND.md
[review]: review-security/SKILL.md
[auditor]: ../../agents/security-auditor/AGENT.md
[rules]: ../../rules/security/RULE.md
[gitleaks]: ../../tools/gitleaks/README.md
[osv]: ../../tools/osv-scanner/README.md
[opengrep]: ../../tools/opengrep/README.md
[prepare]: ../../commands/prepare-security/COMMAND.md
[secrets]: ../../commands/check-secrets/COMMAND.md
[dependencies]: ../../commands/check-dependencies/COMMAND.md
[authorization]: review-authorization/SKILL.md
[threats]: model-threats/SKILL.md
[fix]: fix-vulnerability/SKILL.md
[gate]: ../../commands/review-delivery/COMMAND.md
[article]: https://manodeyvin.com.br/p/5-vacilacoes-de-seguranca-que-a-ia
