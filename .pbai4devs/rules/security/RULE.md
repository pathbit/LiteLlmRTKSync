---
trigger: always_on
description: Preserves access, data, and input controls during changes.
---

# Security

When you touch authentication, permissions, data, inputs, or dependencies, use
[review-security](../../skills/security/review-security/SKILL.md).
Access decisions belong to the server and the resource, not only to the
interface. Review RLS/policies in PostgreSQL and Security Rules in Firebase,
according to the stack.

Validate inputs, use parameterized queries, and encode output for its context.
Uploads and abuse limits need their own rules. Do not treat every public key
as a secret, and do not expose real credentials in code, bundles, logs, or proof.

Scanners surface signals; they do not replace analysis and authorization tests.
Do not suppress findings without triage, do not disable controls to make tests
pass, and do not claim security for a scenario that was not run.
