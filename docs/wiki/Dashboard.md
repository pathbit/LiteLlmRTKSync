# Dashboard

English | [Português (Brasil)](Dashboard-pt-BR.md) | [Español](Dashboard-es.md)

A single server-rendered page. The HTML is assembled on the server with the data already
embedded — **the browser never queries the proxy**, and no endpoint serves LiteLLM state to an
unauthenticated request. It works with JavaScript disabled; jQuery is there for comfort, not for
correctness.

Available at `http://localhost:9093` when `ENABLE_WEB_DASHBOARD=1` (port `9090` inside the
container, published on `9093` so the three RTKSync dashboards can run side by side).

---

## What the page shows

**Operational metrics.** Four counters: virtual keys, teams, keys expiring soon or expired, and limit
findings. A counter the last cycle could not read is a dash, never a zero: after a failed cycle,
virtual keys and teams show what the dashboard can read now. A table whose list the proxy did not give says so,
instead of saying that nothing is registered.

**Virtual keys.** Each key with its expiry countdown. A key whose expiry is already past is
separated from one merely inside the margin — they need different actions. A key with **no
declared expiry** is reported as *undeclared*, never as "unlimited": an absent value is missing
data, not a promise of eternity. A key whose limit is zero is shown as blocked or over budget, not
as active.

**Identification without exposure.** A key with an alias is shown by its alias. A key without
one has only its token as an identifier, and the token is shown **masked to the last six
characters**. A key is a credential; printing it whole to make a table readable would trade one
problem for a worse one.

**Models.** What is registered and whether each one carries a credential — *whether*, never
which. The provenance cell reads `Named credential` when the model is bound to one, and
**`Not exposed by the gateway`** otherwise: `GET /model/info` runs `pop("api_key", None)` before
answering, so a model with a perfectly valid inline key arrives here indistinguishable from one
with no credential at all. Calling that "none declared" would send the operator looking for
configuration that is already in place.

**The credential verdict comes from the proxy.** Since the record never carries the key, the
status column asks `GET /health` on the proxy itself — which makes a real call to each provider
with the key it actually holds — and translates the answer into `Accepted`, `Rejected`,
`Rate limited` or `Unreachable`. A model the gateway did not judge stays `Not checked`, because
inventing a verdict is worse than admitting the gap. The whole path runs under
`CREDENTIAL_CHECK_ENABLED` and costs one real provider call per model per cycle. To see it with
real data, see [Test Bench](Test-Bench.md).

OpenCode Go answers the health check with `400 MissingSessionID`, so its keys show as not judged.
Add `extra_headers: {"x-opencode-session": "<any fixed value>"}` to the deployment's
`litellm_params` to get a verdict.

**The team column carries the alias, not the raw id.** `/key/list` returns `team_alias` null on
every key, so the name is joined in from `/team/list` at render time. The id stays in the cell's
`title`, and a team the proxy did not list shows the id.

**A detail button per row.** Each line of both tables ends in a narrow `(i)` column that opens a
modal with the full detail: for a virtual key, its team, the expiry instant, `rpm_limit`,
`tpm_limit`, the budget cap and the models it may call; for a model, its provider, its API
base and where its credential comes from. Same pattern as the siblings, for the same reason —
a limit or an address squeezed into a cell pushed the readable columns off the screen. What is
absent reads *not declared*, never "unlimited", and the key itself never appears.

**Limit coherence.** The screen counts the limit findings and lists them in the scheduler's
**Logs**; `--status` prints each one with the field, both values and the consequence. See
[Rate Limit Coherence](Rate-Limit-Coherence.md).

**Proxy liveness.** A card against `/health/liveliness`, so "the dashboard is up" and "the proxy is
up" are never confused for each other. It also reads OFFLINE while the most recent read of
`/key/list` or `/team/list` is refused, as described under `/healthz` in
[Troubleshooting](Troubleshooting.md).

**Inspection scheduler.** Shows the next run, how many findings have accumulated and the result
of the last cycle. The **Logs** button opens the history: one entry per cycle, each with the
actions that cycle produced — a limit above its cap, a provider key refused, a route that
could not be read. Without it, a counter reading zero cannot be told apart from a cycle that
failed. `CRON_ENABLED=0` stops the automatic loop; the **Run now** button and the history keep
working.

**One cycle trigger.** The header's **Sync now** button and the scheduler card's **Run now** submit
the same route, `/actions/cron`.

---

## Routes

| Route | Method | Purpose |
| :--- | :--- | :--- |
| `/healthz` | GET | Unauthenticated health probe. `200 OK`, or `503 LITELLM_UNREACHABLE` when the proxy does not answer or its administrative API cannot be read |
| `/` | GET | The dashboard |
| `/api/status` | GET | Counters and the key summary as JSON, including the boolean `gatewayReachable`. See [Status JSON](#status-json) |
| `/api/cron-status` | GET | Scheduler state and run history as JSON |
| `/actions/refresh` | POST | Reload the page from the last known state |
| `/actions/cron` | POST | Run a cycle now, through the scheduler — the header's primary button |
| `/actions/test-gateway` | POST | Probe the proxy's liveness right now |
| `/actions/language` | POST | Store the interface language |
| `/actions/credentials` | POST | Change the dashboard password |
| `/credentials-updated` | GET | Confirmation page after a password change |

Only `/healthz`, the sign-in page, the password-change confirmation below, `robots.txt`, the
favicon and the single sign-on round trip are open; everything else needs a session or Basic Auth.
`/healthz` is open because it is what the container's `HEALTHCHECK` calls, and it reveals nothing
beyond whether the proxy can be read.

`/credentials-updated` is served **before** the authentication check on purpose: the password
change has just ended every session, and demanding one there would send the operator to the
sign-in screen without saying the change succeeded.

### Status JSON

`GET /api/status` answers from the last cycle:

| Field | Type | Meaning |
| :--- | :--- | :--- |
| `lastCycleFailed` | boolean | The last cycle could not read everything it had to |
| `timestamp` | string or `null` | When that cycle ran, `null` before the first one |
| `keys`, `teams`, `models`, `expiring`, `invalidCredentials`, `limitFindings` | integer or `null` | The counters of that cycle; `null` for what it could not read (`invalidCredentials` too when the proxy's `/health` gave no verdict), and all of them before the first cycle |
| `summary` | object | Keys per state; empty when the keys were not read |

`null` means unknown, not zero: a monitor that adds these up has to tell the two apart.

---

## Language

New installations start in English, with Portuguese and Spanish in the flag selector; an
installation upgraded from 1.1.0 where nobody had chosen a language stays in Portuguese. The choice is
stored on the server, in the dashboard's own preferences database, so it survives a browser change and
a cache wipe.

What a cycle writes follows it too: the offline card, the cycle log, the limit findings and the
verdict on each model. The log file, `--status` and the JSON routes stay in English, and what a
provider or the proxy answered is quoted as it came.

Flag icons come from `flag-icons` on jsDelivr; the Content-Security-Policy allows that host for
images precisely so the flags render.

---

## Security of the page itself

- **Security headers on every response**, the `401` that scripts get included, with a
  **Content-Security-Policy** among them.
- **Cross-origin `POST` is refused**: see [Authentication](Authentication.md#cross-origin-requests).
- **No credential ever reaches a response body, a log line or a banner** — not the master key,
  not a virtual key, not the dashboard password.

---

## Changing the password

The form writes the new password to the dashboard's own storage, inside the data directory. It asks for
the current one, except in a session opened with the recovery credential.

If `DASHBOARD_PASSWORD` is set in the environment, the environment is the source of truth and the
dashboard **refuses** the change with an explicit notice: *Credentials for this dashboard are
managed outside it. Change them where the service is configured, then restart it.* Accepting it
would be worse: the change would appear to work and be lost at the next recreate.

See [Authentication](Authentication.md).

---

## Reaching the gateway's own admin UI

The LiteLLM proxy ships its own admin interface, and it is **not** this
synchronizer's dashboard. Two different products and two different addresses —
confusing them costs an afternoon. In the example compose they share the user,
each with its own password:

| | Address | Credential |
| :--- | :--- | :--- |
| This synchronizer's dashboard | `http://127.0.0.1:9093/` | `DASHBOARD_USER` / `DASHBOARD_PASSWORD` |
| LiteLLM's own admin UI | `http://127.0.0.1:8083/ui/login/` | `DASHBOARD_USER` / `LITELLM_UI_PASSWORD`, which the example compose hands to the proxy as `UI_USERNAME` / `UI_PASSWORD` |

Measured on LiteLLM 1.115.0: with those two variables set the login refused the
`LITELLM_MASTER_KEY` and accepted only that pair; with both unset it accepted
`admin` with the master key as the password. Either way the login hands the
browser a key with the role `proxy_admin`, so this password administers the
whole proxy: see [Remote Access](Remote-Access.md).

**Use `/ui/login/`, with the trailing slash.** On LiteLLM 1.115.0 the older
`/sso/key/generate` no longer shows a form: it answered `303` to `/ui/login`,
and `/ui/login` without the slash answered `307` to the address above.

**A trap worth knowing about:** the admin UI keeps the virtual key it is using
in the browser's own storage. Recreate the proxy's database — which is what
`docker compose down -v` does — and that key stops existing, while the browser
keeps sending it. Every call then answers:

```
{"error":{"message":"Authentication Error, Invalid proxy server token passed.
 Received API Key = sk-...  Unable to find token in cache or
 `LiteLLM_VerificationTokenTable`","type":"token_not_found_in_db","code":"401"}}
```

Nothing is broken: the browser is holding a credential that the database no
longer knows. Clear the site data for that origin, or open the login page again,
and it asks for the user and the password from scratch.
