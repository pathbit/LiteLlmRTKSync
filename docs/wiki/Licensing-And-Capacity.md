# Licensing and Capacity

English | [Português (Brasil)](Licensing-And-Capacity-pt-BR.md) | [Español](Licensing-And-Capacity-es.md)

"We are twelve developers — how many licences do I buy?" is the question everyone
arrives with, and in this repository it is **the wrong shape of question**.

The siblings multiplex consumer subscriptions: for them a licence is an account,
with a holder, and the count is the answer. LiteLLM multiplexes **virtual keys
issued over an API credential you already own**. Nobody buys "one more licence"
here. You split a cap you already bought, and you move up a tier when it gets
tight. What you size is not a headcount — it is `rpm_limit`, `tpm_limit` and a
budget, arranged in a chain that this tool exists to check:

```
Σ (keys of a team)  ≤  team ceiling  ≤  PLATFORM_*  ≤  the provider's API tier
```

The bottom link is what [Rate Limit Coherence](Rate-Limit-Coherence.md) verifies and
reports. The top link is **published**, so unlike the subscription path this one
resolves to real numbers. This page is how you get from a headcount to those
numbers, and back to the dashboard that tells you whether you got it right.

---

## What is published, and what is not

**Consumer subscriptions publish no absolute capacity.** Anthropic publishes a
window and a multiplier — *"Your session-based usage limit will reset every five
hours"*, *"Max 5x provides five times more usage per session than the Pro plan"* —
and never a number
`[SOURCE: https://support.claude.com/en/articles/11049741-what-is-the-max-plan — read 2026-09-12]`.
Its limits page says usage depends on *"the length and complexity of your
conversations, the features you use, which Claude model you're chatting with, and
the effort level you've selected"*
`[SOURCE: https://support.claude.com/en/articles/11647753-how-do-usage-and-length-limits-work — read 2026-09-12]`.
That is why a table reading "1 licence = 4 devs" cannot be written honestly by
anyone, here or in the sibling wikis.

**The API path is the exception, and it is this project's path**
`[SOURCE: https://platform.claude.com/docs/en/api/rate-limits — read 2026-09-12]`:

| Tier | RPM (Opus 5 / Sonnet 5) | ITPM | OTPM | Monthly spend cap |
| :--- | ---: | ---: | ---: | ---: |
| Start | 1,000 | 2,000,000 | 400,000 | US$ 500 |
| Build | 5,000 | 5,000,000 | 1,000,000 | US$ 1,000 |
| Scale | 10,000 | 10,000,000 | 2,000,000 | US$ 200,000 |

Two caveats from the same page matter to a team onboarding on a single day: new
organizations may start in the **Evaluation tier, with limits below the standard
limits** shown there, and a sharp increase in usage triggers **acceleration
limits** (429). The tier chosen below is the steady-state tier, not the first
day's.

**That table is Anthropic's, and LiteLLM is multi-provider on purpose** — every
entry in `/model/info` carries its own `provider`
`[SOURCE: src/litellm_rtksync/models.py, RegisteredModelRecord.provider]`. For each other provider in your
catalog the top of the chain is *that* provider's published rate-limit page,
which you have to read and cite with URL and date, the way this page cites Anthropic's.
Do not assume symmetry between vendors; only Anthropic's was read here.

## The one rule that changes the arithmetic

Quoted exactly from the same page: *"For most Claude models, only uncached input
tokens count toward your ITPM rate limits."* `input_tokens` counts,
`cache_creation_input_tokens` counts, `cache_read_input_tokens` **does not**. In
the history measured below, **98.2% of all tokens moved are cache reads**, and the
ratio between median total input and median input that counts is **23.6×** — on
this corpus, at this instant; the ratio moves with the workload, so measure your
own. Size this gateway's path by summing total tokens and you buy something like
twenty times the tier you need.

The rule is from the rate-limit page of the **API**, which is exactly where
LiteLLM sits — so here demand is measured in uncached input. The subscription
meters of the sibling gateways promise nothing of the sort, which is why their
pages use total tokens instead.

## The demand, measured

`[SOURCE: tools/measure_agent_usage.py over ~/.claude/projects/**/*.jsonl, one
machine, snapshot taken 2026-09-13T02:11:02Z]`

**Read the block below as a snapshot, not as a constant.** The corpus is one
operator's own Claude Code history, and it grows with every session: running the
script again on this same machine gives different numbers — it gave a different
answer on every single run while this page was being rewritten. So the numbers
here are dated to the second and
tied to one machine, and **the only profile that should size your chain is the
one you get running the script yourself**. What reproduces across machines is the
method; the values never were going to.

This is the script's complete output at that instant — every line it prints, none
edited:

```
== full history (no session filter) ==
type=assistant lines with usage             : 36200
distinct message.id                         : 16698
inflation factor from counting lines        : 2.17x

== sample (sessions with >= 10 turns and >= 300s active) ==
sessions analyzed                           : 134
unique turns (dedup by message.id)          : 7441
T_in  input counted for ITPM     median     : 3745
T_in  input counted for ITPM     p90        : 7668
T_out output                     median     : 732
T_out output                     p90        : 1351
T_cache cache read               median     : 83413
T_tot total input (counted+cache) median    : 88353
T_tot total input (counted+cache) p90       : 205437
R_h   requests per active hour   median     : 213
R_h   requests per active hour   p90        : 342
cache read share of total                   : 98.2%
total input / counted input ratio           : 23.6x
peak concurrent sessions                    : 13
```

**The two headings are two different universes, and mixing them is the easiest
mistake to make here.** `full history` walks every line of the history, unfiltered.
`sample` keeps only sessions with at least 10 turns and 300 active seconds,
because a three-message session says nothing about pace, and pace is what the
rest of the block measures. That is why the 7,441 turns of the sample and the
16,698 distinct ids of the history are **not** the same quantity: the filter is
`MIN_TURNS_PER_SESSION` and `MIN_ACTIVE_SECONDS`, and the script prints it in the heading.

Three caveats travel with those numbers, and none of them is decoration:

1. **Deduplication is not optional.** One API response is written to several
   `type: "assistant"` lines — the text plus each tool block — repeating the same
   `message.id` and the same `usage`. Counting lines inflates everything by
   **2.17×** — `36,200 lines against 16,698 distinct ids`, the three lines under
   `full history` above, printed by the same script in the same run. Any
   consumption figure derived from Claude Code JSONL without dedup by
   `message.id` is wrong by a factor of two.
2. **23.6× is a ratio of two medians**, not the median of the ratios: an order of
   magnitude, not accounting.
3. **The machine measured runs orchestration with subagents.** Read
   `R_h ≈ 213 req/h` as *one agent session* — a request every ~17 s — not as *one
   developer typing*. Interactive CLI use without subagents measures lower. Run
   the script on your own machine before trusting the table below.

## Sizing the chain — the table that does resolve

`[SOURCE: tools/sizing.py, run 2026-09-13, with the measured profile above and the
published tier table]`

`c` is the concurrency factor: the fraction of the team requesting at the same
moment. **`c` and the slack `F` are chosen, not measured.** The 0.4 / 0.6 /
1.0 and the 30% below were chosen, and are varied across the rows on purpose, to
show how far they move the answer — `tools/sizing.py` is the place where those two
numbers were *picked*, so citing it as their source would be circular. Measure
your own `c` in the spend log, the way the dashboard section below describes, and
replace them. The arithmetic is per minute, because a per-minute cap blows
before a per-window one does:

```
RPM_required  = N × c × R_h / 60 × (1 + F)
ITPM_required = RPM_required × T_in        (uncached input — see the rule above)
OTPM_required = RPM_required × T_out
```

**Median profile** (`R_h`=213, `T_in`=3,745, `T_out`=732), slack `F` = 30%:

| devs | c | sessions | RPM | ITPM | OTPM | smallest tier |
| ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| 3 | 0.4 | 1.2 | 6 | 20,740 | 4,054 | Start |
| 3 | 0.6 | 1.8 | 8 | 31,110 | 6,081 | Start |
| 3 | 1.0 | 3.0 | 14 | 51,850 | 10,135 | Start |
| 12 | 0.4 | 4.8 | 22 | 82,959 | 16,215 | Start |
| 12 | 0.6 | 7.2 | 33 | 124,439 | 24,323 | Start |
| 12 | 1.0 | 12.0 | 55 | 207,398 | 40,538 | Start |
| 40 | 0.4 | 16.0 | 74 | 276,531 | 54,051 | Start |
| 40 | 0.6 | 24.0 | 111 | 414,796 | 81,076 | Start |
| 40 | 1.0 | 40.0 | 185 | 691,327 | 135,127 | Start |

**p90 profile** (`R_h`=342, `T_in`=7,668, `T_out`=1,351), same slack:

| devs | c | sessions | RPM | ITPM | OTPM | smallest tier |
| ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| 3 | 0.4 | 1.2 | 9 | 68,184 | 12,013 | Start |
| 3 | 0.6 | 1.8 | 13 | 102,276 | 18,020 | Start |
| 3 | 1.0 | 3.0 | 22 | 170,460 | 30,033 | Start |
| 12 | 0.4 | 4.8 | 36 | 272,735 | 48,052 | Start |
| 12 | 0.6 | 7.2 | 53 | 409,103 | 72,079 | Start |
| 12 | 1.0 | 12.0 | 89 | 681,839 | 120,131 | Start |
| 40 | 0.4 | 16.0 | 119 | 909,118 | 160,175 | Start |
| 40 | 0.6 | 24.0 | 178 | 1,363,677 | 240,262 | Start |
| 40 | 1.0 | 40.0 | 296 | 2,272,795 | 400,436 | **Build** |

Both tables are the script's full output — nine rows per profile, nothing
selected out.

Three things to read off it:

- **Forty developers on the median profile still fit in Start.** Only the extreme
  corner — forty devs, all concurrent, on the p90 profile — asks for Build, and
  what pushes it there is **ITPM** (2.27 M against 2.00 M) with **OTPM** crossing
  by a hair right behind it (400,436 against 400,000). RPM is not close: 296
  against 1,000.
- **The burst cap is rarely what hurts.** At `c` = 0.6 on the median profile,
  Start's 1,000 RPM covers 120× the demand of three devs, 30× of twelve and 9× of
  forty.
- **`c` and `N` enter the formula the same way** — `U_sim` is their product, so
  doubling either doubles the demand. What makes `c` worth measuring is not extra
  leverage in the arithmetic; it is that you already know `N` exactly and are
  guessing `c`. Forty devs at `c` = 0.4 and twelve at `c` = 1.0 land in the same
  tier, which is a fact about the guess, not about the formula.

## From the table to `PLATFORM_*`

This is the whole point of the page. The tier you picked is the top of the chain,
and LiteLLM has no field for it — so it comes from the environment
`[SOURCE: src/litellm_rtksync/config.py, Settings.from_env]`:

```bash
PLATFORM_RPM_LIMIT=1000
PLATFORM_TPM_LIMIT=2000000
PLATFORM_MAX_BUDGET=500
```

**But check the unit before you copy the number.** The provider's ITPM counts
uncached *input*; LiteLLM's `tpm_limit` counts something else, and which one
depends on the proxy you are running. Verified by reading the LiteLLM upstream
vendored at `tmp/litellm`, commit `2618071`, which declares version **1.102.0** at
`pyproject.toml:3` — read 2026-09-12. The line numbers below are from that tree,
and resolve upstream at `https://github.com/BerriAI/litellm/blob/2618071/`:

- The default limiter is **v3** — the hook registry binds
  `parallel_request_limiter` to the v3 handler
  `[SOURCE: litellm/proxy/hooks/__init__.py:21]`. Its rate-limit type defaults to
  `total` `[SOURCE: litellm/proxy/hooks/parallel_request_limiter_v3.py:4002]`, and
  for `input` and `total` it **subtracts cached tokens** — *"providers like AWS
  Bedrock don't count cached tokens toward rate limits"*
  `[SOURCE: same file, lines 3715-3761]`. So `tpm_limit` ≈ uncached input **plus
  output**: on the measured profile that is 4,477 tokens per request against the
  3,745 the provider's ITPM counts, and setting `PLATFORM_TPM_LIMIT` to the tier's
  ITPM is conservative by about **20%** — `tools/sizing.py` prints that comparison
  for both profiles. Fine.
- The **legacy** limiter counts `usage.total_tokens` whole, cache reads included
  `[SOURCE: litellm/proxy/hooks/parallel_request_limiter.py:37-41]`. It comes back
  only when `LEGACY_MULTI_INSTANCE_RATE_LIMITING` is true
  `[SOURCE: litellm/proxy/hooks/__init__.py:31]`. On that path `tpm_limit` and ITPM
  differ by the full **23.6×** of the cache ratio, and a `PLATFORM_TPM_LIMIT`
  copied straight from the tier throttles you at roughly 4% of what you paid for.

Check which one your proxy runs before copying the number: your LiteLLM version
and that feature flag, in your own deployment.

Then split downward — team caps under the platform, key caps under their
team — and use `--status` as the gate:

```bash
litellmrtksync --status --url http://127.0.0.1:8083
```

**Declaring `PLATFORM_*` above your tier is writing fiction into the environment**
— the same failure this project exists to catch, one level up. A key that claims
600 against a team capped at 60 gets 60; a platform that claims 5,000 RPM against
a Start tier gets 1,000, and in both cases the record says otherwise and nothing
complains. The four fields compared live in `CAP_FIELDS`
`[SOURCE: src/litellm_rtksync/gateway.py]`.

Leaving `PLATFORM_*` empty is a **choice, not an error** — `--status` lists a key
with nothing above it as `[UNCAPPED  ]` and goes on comparing key against team. But an empty platform level
means the sizing above was never written down anywhere the tool can check. Full
variable reference in [Configuration](Configuration.md).

## What this synchronizer shows you about it

Capacity questions have a specific screen: the **virtual keys** table on the
[Dashboard](Dashboard.md) and the detail modal behind each row's `(i)` button. Field
by field, with the names as the code writes them:

| Question | Field | Where it is read | Dashboard label |
| :--- | :--- | :--- | :--- |
| What did this key promise per minute? | `rpmLimit`, `tpmLimit` | `VirtualKeyRecord.to_dict` | *RPM limit*, *TPM limit* (`locales/en.json`) |
| What is its cap in money? | `maxBudget` | `VirtualKeyRecord.max_budget` | *Budget ceiling* (`locales/en.json`) |
| How much has it burned? | `spend` | `VirtualKeyRecord.spend` | *Spend* (`locales/en.json`) |
| Did it hit the cap? | `healthStatus` = `over_budget` | `VirtualKeyRecord.health` | *Budget exhausted* (`locales/en.json`) |
| How many keys hit it? | `summarize` | `models.py` | header counter, `/api/status` |
| Is the declared chain coherent? | `capValue`, `capLevel`, `severity` | `evaluate` (`gateway.py`) | *Limit findings* |

Four readings that are easy to get wrong:

**`over_budget` is the saturation signal, and it is a fact, not a forecast.** It
fires when `spend >= max_budget` `[SOURCE: src/litellm_rtksync/models.py, VirtualKeyRecord.budget_exhausted]`,
constant `HEALTH_OVER_BUDGET` `[SOURCE: src/litellm_rtksync/models.py]`, badge
rendered from `HEALTH_PRESENTATION` in `render.py`. A key that reaches it every budget period is
under-sized; a key that never comes close is slack you can hand to someone else.
That count, per key per period, is the only evidence that closes the loop — the
rest is projection.

**An absent budget reads *not declared*, never "unlimited."** An absent value is
missing data, not a promise. A budget of `0` is a different thing: a limit of
zero, as *Zero is a limit of zero* in
[Rate Limit Coherence](Rate-Limit-Coherence.md) explains.

**`SEVERITY_UNCAPPED` says *this key* has nothing above it — read it precisely.**
A key's cap level is its team when it has one, and the platform default only when
it has none `[SOURCE: src/litellm_rtksync/gateway.py, evaluate]`; the finding fires
when that level declares nothing for the field
`[SOURCE: src/litellm_rtksync/gateway.py, evaluate]`. A key inside a capped team will
**not** raise it, however empty `PLATFORM_*` is. The real cost of an empty
platform level is quieter, and it is in the second loop: a team is compared
against the platform only when **both** values exist, otherwise the field is
skipped `[SOURCE: src/litellm_rtksync/gateway.py, evaluate]`. With `PLATFORM_*` unset,
a team declaring 5,000 RPM on a Start tier is never examined at all. Sizing a tier
and not writing it into the environment does not merely omit a warning; it
switches off the check that would have caught you.

**And the boundary: the dashboard shows declared caps and cumulative spend — it
does not show `R_h` or `T_in`.** The client reads `/key/list`, `/team/list`,
`/model/info`, `/health`, `/router/settings` and `/health/liveliness`, and nothing
else `[SOURCE: src/litellm_rtksync/gateway.py, GatewayClient]`; see
[Architecture](Architecture.md) for why the administrative API is the only surface it
touches. For per-hour rate and per-request tokens, query LiteLLM's own spend log
grouped by hour — each entry already carries key, model and tokens — or run
`tools/measure_agent_usage.py` against your agent history. The same log is where
`c` comes from — the one input above that is chosen rather than measured:
count **distinct keys active in a minute, divided by `N`**, over a working week.
Replacing that guess with a measurement is the single most valuable thing you can
do to the table above, because `N` you already know exactly. This is
a boundary of the tool, not a gap in it: it validates what was declared, and
declaring is what you do after measuring.

## Two clocks, and only one scales with headcount

| | Key validity | Capacity |
| :--- | :--- | :--- |
| Field | `expiresAt`, `remainingSeconds` (`VirtualKeyRecord`) | `max_budget`, `rpm_limit`, `tpm_limit` |
| State | `expiring_soon`, `expired` (`models.py`) | `over_budget` (`models.py`) |
| Symptom | the request is refused as unauthenticated | 429, or spend frozen at the cap |
| Fix | reissue the key | wait for the budget period, or raise the cap |
| Scales with team size? | **No** | **Yes** |

A key expiring at 2am is not a capacity problem and buying tier does not fix it.
Both live in the same modal, which is precisely why they get confused.

## The constraint that must not stay buried

Everything above sizes **technical capacity**. It does not authorise sharing a
subscription, and the provider's text is explicit
`[SOURCE: https://code.claude.com/docs/en/legal-and-compliance — read 2026-09-12]`:
*"OAuth authentication is intended exclusively for purchasers of Claude Free, Pro,
Max, Team, and Enterprise subscription plans…"* and *"Customers may not pay for,
resell, or intermediate Claude usage on their end users' behalf. Each end user
must authenticate with their own Anthropic API key, Claude subscription plan
credentials, or 3P inference provider credential."*

For the subscription path this closes the question without measuring anything:
**twelve devs, twelve subscriptions**, each bought and authenticated by its holder.
That is the sibling gateways' answer, and their pages carry it.

**This gateway is the path the same text explicitly permits**: *"This does not
restrict how customers provision and manage their own API keys … for use by the
customer's own authorized users."* An organisation API key, billed to the
organisation, split into virtual keys per team and per developer, is exactly the
arrangement described — and the chain above is how you keep the split honest.

One line on egress, because it is the siblings' shape and not this one's: what
draws attention is many accounts leaving through one address. Here the
arrangement is one organisation key, and on LiteLLM v1.115.0 the proxy came from
the container's environment and held for the whole instance: with both proxy
variables set, every provider request used it except to the hosts named in
`NO_PROXY`, and none of the five per-model settings tried changed that.
[Egress Testing](Egress-Testing.md) is how you check where the traffic actually
leaves from.

## Reproducing all of it

```bash
python3 tools/measure_agent_usage.py    # your demand profile
python3 tools/sizing.py                 # the tables above, with your constants
```

`tools/sizing.py` separates its inputs by provenance, and the separation is the
point: `PROFILES` is **measured** (a snapshot copied from the run above, stamped
in `PROFILE_SOURCE`), `API_TIERS` is **published**, and `TEAM_SIZES`,
`CONCURRENCY` and `SLACK` are **chosen** — the knobs. Replace the profile
with your own output and the tables recalculate.

Both scripts are versioned on purpose — a number without a script that reproduces
it becomes, given enough time, an invented number. Note what that buys and what
it does not: it makes the **method** reproducible, not the values. The demand
profile is a snapshot of one growing corpus and will never come back the same,
which is why it is dated to the second above instead of being presented as a
constant. The published tier table and the sizing arithmetic, on the other hand,
reproduce exactly.

`tools/measure_agent_usage.py` reads **only** numeric `usage` fields, `message.id`
and `timestamp`. No conversation content is read, aggregated or printed.

And to inspect what was actually injected into the service, always run
`docker compose config` with `--no-interpolate` — without it the command prints
`LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`, `DASHBOARD_PASSWORD` and `LITELLM_UI_PASSWORD` to your
terminal:

```bash
docker compose -f docker-compose.example.yml config --no-interpolate
```
