---
name: review-authorization
description: Verifies identity, per-resource permissions and isolation between users.
---

# Review authorization

Identify the subjects, roles, resources and allowed operations. Read routes,
middleware, data policies and tests; do not infer authorization from the
interface. If the contract does not exist, gather the questions before proposing
changes.
Use the language saved in the kit state. Distinguish observed behavior from
potential impact and justify severity by proven exposure; when usage or reach
are not known, state that limitation.

Check server-side authentication and authorization in every sensitive operation,
including tamperable IDs, batch operations and administrative actions.
In PostgreSQL/Supabase, review RLS, policies, roles and privileged access.
In Firebase, review Security Rules and privileged SDKs; they are separate
controls.

With synthetic accounts in the authorized local environment, prove at least:

- An unauthenticated visitor gets the expected refusal.
- User A accesses their own resource and cannot access B's by changing the
  identifier.
- A regular user cannot perform the admin action by calling the API directly.
- Listings, updates and deletions follow the same isolation.

Use API tests and, when there is an interface, the browser as described in
[verify-work](../../project/verify-work/SKILL.md).
Do not create real accounts or use production data for this proof.
Without a runnable application or test identities, record **not verified**.
Deliver the permission matrix, results and findings without secrets in
`.agent-tests/security/`, using the
[template](../../../templates/security-review/TEMPLATE.md).
