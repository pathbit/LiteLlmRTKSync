# Troubleshooting

English | [Português (Brasil)](Troubleshooting-pt-BR.md) | [Español](Troubleshooting-es.md)

Concrete symptoms, and what each one actually means.

---

## The container is `unhealthy` forever

**With the dashboard disabled.** The image ships a `HEALTHCHECK` that probes `/healthz`, and only
the dashboard serves it. With `ENABLE_WEB_DASHBOARD=0` the probe can never succeed, so the
container is marked unhealthy permanently — which also stops any `depends_on: service_healthy`
from ever being satisfied. Disable the check along with the dashboard:

```yaml
healthcheck:
  disable: true
```

**With the dashboard enabled.** Then `/healthz` is answering `LITELLM_UNREACHABLE`: the dashboard is
up and the proxy could not be read. See the next entry.

---

## `/healthz` answers `LITELLM_UNREACHABLE`

The dashboard is running and answers 503. The answer is cached for up to 30 s and dropped at the end
of every cycle, so it never outlives what the cycle has just read. It has two causes.

**The proxy answered, but the most recent read of `/key/list` or `/team/list` failed**: master key
refused (401 or 403), no administrative API at that address (404 or 501), a redirect, or a 200
without the administrative format. The body says `LITELLM_UNREACHABLE` in these cases too; the
cause is in the log (`master key refused` for the first), and the three entries below cover the
other messages. `/healthz` returns to 200 when that route is read correctly again.

**The proxy is not answering `/health/liveliness` with 2xx.** In order of likelihood:

1. **Wrong address.** Inside Compose, `LITELLM_URL` must be the *service name*
   (`http://litellmrtk-router:4000`), not `localhost` — `localhost` inside the synchronizer's container is
   the synchronizer itself.
2. **The proxy is still booting.** LiteLLM runs Prisma migrations on first start; it can take
   more than a minute. `start_period` on its healthcheck should allow for that. Measured on
   v1.115.0, in two runs: healthy 16 to 52 s after start, 0.8 to 1.0 GiB of memory at rest (a
   1.5 GiB limit was enough).
3. **The proxy is genuinely down.**

```bash
docker exec litellmrtk-sync /opt/venv/bin/python3 -c \
  "import urllib.request;print(urllib.request.urlopen('http://litellmrtk-router:4000/health/liveliness',timeout=5).status)"
```

---

## `... answers (HTTP 404) but does not expose the LiteLLM management API`

`LITELLM_URL` reaches a server that answers, but has no `/key/list` or `/team/list` (`HTTP 501`
when it is a `litellm-gateway` binary running alone). In a deployment split into gateway and
backend, point `LITELLM_URL` at the backend, port `4001`. A gateway written only in Rust has no
such API and is not supported. See [Gateway Variants](Gateway-Variants.md).

---

## `... answers (HTTP 200), but not in the shape of the LiteLLM management API`

The address answered 200 with an empty body or with JSON that is not a list of keys or teams, so
the cycle fails instead of reporting zero keys. Check that `LITELLM_URL` is the address of the
LiteLLM proxy itself.

---

## `LITELLM_URL redirected to <Location> (HTTP <status>)`

The administrative client does not follow redirects, because the master key would travel to the
redirect target. Set `LITELLM_URL` to the final address of the proxy.

---

## Every key reports "Not declared"

`/key/list` returns bare strings instead of objects unless it is called with
**`return_full_object=true`**. Without the full object there are no `rpm_limit`, `tpm_limit` or
team association to compare, so nothing can be checked. The client always sends the parameter.
Against a proxy version that ignores it, the read fails with
`/key/list: the proxy returned <n> key(s) as identifiers only, ...` instead of reporting zero
keys, and `/healthz` answers 503. Report it — the version matters.

---

## The cycle reports models as failing on a brand-new install

`/model/info` answers **500**, not 200 with an empty list, when no model is registered. That is a
normal state for a fresh installation. The client tolerates it and reports an empty catalog;
each section degrades on its own, so the key and team checks keep working.

---

## An incoherent limit is reported and the numbers look fine to me

Read the message: it names both values and which one applies. The most common surprise is that
**a key *below* its team is never reported** — that is a deliberate tightening. Only a value
*above* the applicable cap is a finding.

The second most common: `0` is a **limit of zero**, not "no limit". A key or a team that declares
`0` in a limit field is reported, because the gateway refuses every request of that key.

See [Rate Limit Coherence](Rate-Limit-Coherence.md).

---

## `--status` exits 1 and I expected 0

That is the contract: `--status` exits `1` when it finds an incoherent limit or a limit of zero,
so it works as a CI gate, and `2` on an operational or configuration error. If you want the
report without the gate, ignore the exit code: `litellmrtksync --status || true`.

---

## `[ERROR] Invalid configuration: SYNC_INTERVAL='<value>' ...`

`SYNC_INTERVAL` is zero, negative or not an integer. The process stops at start with exit `2`, in
any mode. Set it to a whole number of seconds greater than zero; `--interval` follows the same
rule.

The same line with `LITELLM_MASTER_KEY contains a line break ...` means the master key arrived
with a line break, common when a secret is mounted from a file. Remove it from the value.

---

## The dashboard refuses to change the password

`DASHBOARD_PASSWORD` is set in the environment, which makes the environment the source of truth.
The dashboard says so explicitly rather than accepting a change it would lose on the next recreate.
Change the variable and recreate the container:

```bash
docker compose -f docker-compose.example.yml up -d --force-recreate litellmrtk-sync
```

See [Authentication](Authentication.md).

---

## I lost the dashboard password

The **recovery credential** stays valid after a normal password is set, precisely for this:

```bash
docker exec litellmrtk-sync cat /app/data/.dashboard_recovery
```

Sign in as `admin` with that value and set a new password on the screen.

If the data directory was recreated, the recovery credential was regenerated with it — the log
line at startup names the file.

---

## The stored password disappeared after recreating the container

`DATA_DIR` is pointing somewhere outside the volume. Everything the dashboard stores — preferences,
the hashed password, the recovery file — lives there. The directory is created at startup if it
does not exist, which means a typo produces a working dashboard that forgets everything on restart,
rather than an error.

Check that the path in `DATA_DIR` is the one the volume mounts.

---

## Provider probes all fail in an isolated network

Expected: the proxy, not the synchronizer, calls each provider to ask whether the key is still
accepted, and the proxy has no outbound access. Turn it off and keep the rest:

```yaml
- CREDENTIAL_CHECK_ENABLED=0
```

Expiry watching and limit coherence keep working — neither needs the internet.

---

## A log line I need is missing

Check `LOG_LEVEL`. A `[FAILURE]` line is written at `ERROR`; setting `LOG_LEVEL=WARNING` keeps
failures and warnings and drops the rest.
