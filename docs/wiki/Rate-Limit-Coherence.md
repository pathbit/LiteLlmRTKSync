# Rate Limit Coherence

English | [Português (Brasil)](Rate-Limit-Coherence-pt-BR.md) | [Español](Rate-Limit-Coherence-es.md)

This is the rule the project exists for.

LiteLLM enforces limits at three levels — the **key**, the **team** it belongs to, and whatever
cap the platform itself declares. At request time the **most restrictive** of them wins.
What it does *not* do is check that they agree when you configure them.

## What was verified

Against a real proxy, not a mock:

```
team 'restricted-team'  rpm_limit = 60
key  'key-above-cap'     rpm_limit = 600   ← accepted without complaint
```

The key is created, the record says 600, and the operator believes they have 600. Every request
is measured against 60. Nothing in the proxy, the UI or the API says otherwise. The number in
the record is simply fiction.

Reported upstream: [BerriAI/litellm#40866](https://github.com/BerriAI/litellm/issues/40866).

## The rule

One sentence, applied field by field:

> **No level may declare a value greater than the level above it.**
> **key ≤ team ≤ platform default.**

A key that belongs to a team is compared with its team only, and the team with the platform. A
key without a team is compared with the platform. When the level above declares no value for a
field, the key is listed as having no cap for it — even when `PLATFORM_*` is set and the team is
what left the field empty.

Four fields carry a cap, and each is checked independently:

| Field | What it caps |
| :--- | :--- |
| `rpm_limit` | Requests per minute |
| `tpm_limit` | Tokens per minute |
| `max_parallel_requests` | Concurrent requests |
| `max_budget` | Spend over the budget period |

A key may declare a *smaller* value than its team — that is a deliberate tightening, and it is
never reported. The finding is only raised when the declared value is **greater** than the
cap that will actually apply, or when it is zero.

## Zero is a limit of zero

A `0` in `max_budget`, `rpm_limit`, `tpm_limit` or `max_parallel_requests` of a key or a team is
a limit of zero, not the absence of one. Measured on LiteLLM 1.115.0: a key with `max_budget: 0`
gets HTTP 422 "Budget has been exceeded", and a key with `rpm_limit: 0` gets HTTP 429 on every
request. `tpm_limit`, `max_parallel_requests` and a zero on a team follow the same rule here,
but were not measured live.

So a zero is reported as a finding of severity `incoherent`:

```
[limit] max_budget: key 'zeroed-key' declares 0 — a limit of zero: the gateway refuses every request of this key
```

An absent or null field stays *not declared*. A zero in `PLATFORM_RPM_LIMIT`,
`PLATFORM_TPM_LIMIT` or `PLATFORM_MAX_BUDGET` still means *no cap declared*: those are settings
of the synchronizer, not fields of the gateway.

## The platform cap

The top level comes from the environment, because LiteLLM has no field for it:

```bash
PLATFORM_RPM_LIMIT=600
PLATFORM_TPM_LIMIT=200000
PLATFORM_MAX_BUDGET=500
```

Leaving them empty is **a choice, not an error**. `--status` lists a key with nothing above it
as `[UNCAPPED  ]` for that field, the exit code stays `0`, and a key is still compared against
its team.

This is where the tenant-versus-platform requirement lands: the per-tenant default is the team
cap, the platform-wide one is `PLATFORM_*`, and a tenant is never allowed to declare above
the platform. No gateway applies `PLATFORM_*`: a finding against it means the declared value
breaks this policy and is still the one in force.

## What a finding looks like

Each finding names the field, both values and the consequence — never just "incoherent":

```
[limit] rpm_limit: key 'key-above-cap' declares 600, above the cap of 60
of team 'restricted-team' — in practice the cap applies, not what the key says
```

A key with no alias is identified by its token, **masked** to the last six characters. A key is a
credential; printing it whole to diagnose a limit would trade one problem for a worse one.

## In CI

`--status` exits `1` when it finds an incoherent limit or a limit of zero, and `2` when the proxy
could not be read or the configuration is invalid:

```bash
litellmrtksync --status --url http://127.0.0.1:8083
```

That makes it usable as a gate: a pull request that introduces a key above its team's cap
fails the pipeline instead of being discovered in production.

## What it does not do

It never corrects the number. Lowering a key's limit changes what a real user can do, and that
decision belongs to whoever runs the platform — through LiteLLM's own screens.
