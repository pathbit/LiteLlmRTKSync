---
trigger: always_on
description: Keeps analysis local, tools open source, and evidence free of secrets.
---

# Local execution

In security flows, use open source tools that run locally,
with no mandatory account, paid license, or remote service. Downloading binaries
and public databases is an explicit preparation step; analyzing code is a
separate operation.

Do not send sources, inventories, or credentials to scanner APIs. Turn off
telemetry and remote lookups as documented. If a tool or database
is missing, record it as pending; do not silently switch to a cloud analysis.

Limit tests to the authorized project and environment. Preserve settings,
human content, and client limits. Reports hide secrets and stay in
`.agent-tests/`; binaries and caches stay in the ignored local folders.
The AI client or model has its own data policy: keep secret values
out of the context and use redacted references in the conversation.
