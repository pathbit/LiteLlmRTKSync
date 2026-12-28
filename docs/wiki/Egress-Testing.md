# Testing where the traffic actually leaves from

English | [Português (Brasil)](Egress-Testing-pt-BR.md) | [Español](Egress-Testing-es.md)

Binding an account to a proxy is easy to configure and hard to verify. The
dashboard shows the binding, the pool test says OK, and none of that answers the
question that matters: **when the proxy goes down, does the gateway stop — or
does it quietly go direct, through the machine's own address, carrying the
account's token?**

The difference between those two answers is the difference between isolation and
the appearance of isolation. This page is a bench that answers it empirically.

---

## The bench

```bash
docker compose -f docker-compose.egress-test.yml up -d
tools/check_egress.sh
docker compose -f docker-compose.egress-test.yml down -v
```

Three containers, none of which touch the internet:

| Container | Address | Role |
| :--- | :--- | :--- |
| `litellmrtk-proxy-a` | `10.77.33.11` | an HTTP proxy |
| `litellmrtk-proxy-b` | `10.77.33.12` | a second one, so "went through *a* proxy" and "went through *this* proxy" can be told apart |
| `litellmrtk-echo` | `10.77.33.20` | the referee: answers with the source address it saw |

The referee is what makes this verifiable. It returns JSON with four keys. The
values below show the shape; they were not captured from a run, because the
bench's Squid image was not started for this page:

```json
{"seen_from": "10.77.33.11", "path": "/via-a", "via": "1.1 squid/6.13", "forwarded_for": "10.77.33.1"}
```

`seen_from` is the whole point — no guessing, no third-party IP service, no
dependency on network luck.

## What the script checks

1. **The bench answers** — the referee and both proxies respond.
2. **Baseline** — with no proxy, the referee sees the machine's address.
3. **Through a proxy** — the referee sees the *proxy's* address instead.
4. **Two proxies, two addresses** — what makes one-account-per-address possible.
5. **Proxy down** — the request must **fail**. If it still succeeds, it went
   direct, and that is the silent leak.
6. **Proxy back** — the egress returns with it.

Step 5 is the only one that separates isolation from its appearance.

## Pointing it at a real gateway

The script as shipped drives `curl`, which verifies the bench itself. To measure
the **gateway's** decision, configure the proxy in the gateway and let it make
the request:

**LiteLLM has no proxy-pool API.** Nothing in the administrative surface this
project reads — see [Architecture](Architecture.md) — registers an egress address,
and there is no per-account binding to configure. What LiteLLM honours is the
process-wide proxy environment of the container it runs in, which means there
is one proxy for the whole instance, and no model and no key gets one of its
own:

```bash
# 1. declare the proxy in the compose, under the litellmrtk-router service.
#    It has to go in the file and not into a running container: a container's
#    environment cannot be changed after it starts.
environment:
  - HTTPS_PROXY=http://10.77.33.11:3128
  - HTTP_PROXY=http://10.77.33.11:3128
  - NO_PROXY=localhost,127.0.0.1,litellmrtk-9router

# 2. recreate it
docker compose -f docker-compose.example.yml up -d --force-recreate litellmrtk-router

# 3. put the gateway on the bench network. After the recreate, not before: the
#    new container joins only the networks the compose file declares.
docker network connect litellmrtksync-egress-net litellmrtk-router

# 4. watch the proxy log while traffic flows
docker logs -f litellmrtk-proxy-a
```

`NO_PROXY` is part of the setting. With the two proxy variables alone, LiteLLM
v1.115.0 did not start: it sent to the proxy the requests meant for its own
database engine on `127.0.0.1`, and the container exited with
`Application startup failed`. The health check of the compose file went to the
proxy as well. `litellmrtk-9router` is in the list because the chain to it is
plain `http://` on the stack's own network: without the name there, the proxy
received those requests, could not resolve the name, and the chat failed. Only
that name was measured. A chain to another stack's gateway (`9rtk-router`,
`omnirtk-router`) is also plain `http://` by name, so by the same reasoning its
name belongs in the list; that was not run. That 9Router is another container:
these variables say nothing about where its own requests to the providers leave
from.

A line like `10.77.33.2 TCP_TUNNEL/200 CONNECT api.provider.com:443` is the
gateway's container address going through the proxy — the setting took effect.
Read the host in that line: LiteLLM v1.115.0 also asks the proxy for
`raw.githubusercontent.com:443`, at start-up for its model price map and once
more at the first request to an `anthropic/` model, for a beta-headers file.
Those requests say nothing about provider traffic. For an `http://` upstream
there is no `CONNECT`:
the proxy receives the request itself, with its full URL.

Then stop the proxy and send traffic again. **If the request still succeeds, the
gateway fell back to direct.**

**LiteLLM v1.115.0 did not fall back** (`ghcr.io/berriai/litellm:main-stable`,
measured on 2026-12-25 and again on 2026-12-26). The roles of the bench were
rebuilt on internal Docker networks, with a fake provider as the referee, which
answered in the provider's format (`litellmrtk-echo` does not). The compose
file and the script above were not run against the gateway, and no real
provider was called. The gateway ran with the environment of
`litellmrtk-router`, the three variables above and a CA bundle that trusts the
bench's `https://` referee:

- **proxy up**: the referee saw the proxy's address, and the proxy logged the
  gateway's container, on `/v1/chat/completions` (streaming or not),
  `/v1/embeddings`, `/v1/responses` and `/v1/messages`, for `openai/` and
  `anthropic/` models, over `http://` and `https://`. The referee's range made
  no difference: private (`10.77.33.0/24`) or not (`198.51.100.0/24`, reserved
  for documentation). Lower-case variable names gave the same result;
- **proxy down** (its container stopped, or running with the port closed): every
  one of those requests failed with `500`, with a connection error in the
  message (`Connection error.`, `Cannot connect to host …`). The gateway's log
  counts two retries; a listener put at the proxy's address accepted 3
  connections per request on most routes, 6 on `/v1/messages` with streaming and
  9 on embeddings. The referee received nothing, not even a TCP connection;
- **proxy back**: the traffic left through it again, with no restart of the
  gateway;
- **the health check** the synchronizer triggers on every cycle while
  `CREDENTIAL_CHECK_ENABLED=1`, the default (`GET /health` makes the gateway
  send one request per model), took the same path. With the proxy down it still
  answered `200`, with every model behind the proxy listed as unhealthy;
- with only one of the two variables set, the scheme alone did not decide. The
  first request to a host followed its scheme: with only `HTTPS_PROXY` an
  `http://` upstream went direct, and with only `HTTP_PROXY` an `https://` one
  did. A later request to the same host over the other scheme repeated that
  first answer on chat for `anthropic/` models and on `/v1/responses`, and the
  health check showed the same mix: with only `HTTPS_PROXY`, an `https://`
  upstream went direct after an `http://` request to the same host. Chat on
  `openai/` models and `/v1/messages` on `anthropic/` models went by scheme in
  either order. Set both variables;
- in `NO_PROXY`, a host name or an exact address went direct. A block
  (`198.51.100.0/24`) did not on chat, embeddings, responses and the health
  check, which kept using the proxy, and did on `/v1/messages` for `anthropic/`
  models, which went direct and kept answering with the proxy down. List names
  and addresses, not blocks.

**One variable undoes all of it.** With `DISABLE_AIOHTTP_TRUST_ENV=True` on the
same container, and the proxy variables still set, every one of those requests
went direct: the referee saw the gateway's own address, the proxy logged no
provider request, and taking the proxy down changed nothing.
`DISABLE_AIOHTTP_TRANSPORT=True`, `AIOHTTP_TRUST_ENV=True`, `LITELLM_HTTP2=True`
and `LITELLM_RUST` (`true` or `false`) did not change the result.

Not measured: a real provider on the internet, the Squid image of the bench and
its log line, a proxy that asks for a password, and the other ways of deploying
LiteLLM listed in [Gateway Variants](Gateway-Variants.md).

One proxy for the whole instance, and never one per account, is the cap of
what this setting gives you: what skips it is decided by the destination (the
names and addresses in `NO_PROXY`), and nothing in the administrative surface
this project reads binds an address per account. Five
keys were tried in a model's `litellm_params` (`proxy`, `http_proxy`,
`https_proxy`, `proxy_url`, `proxies`), each pointing at the second proxy: none
changed the path, and on the chat route LiteLLM v1.115.0 forwarded each of them
to the provider inside the request body. So two accounts leaving by two
different addresses is not something you configure inside one instance here —
and whichever arrangement you end up with, this page is how you check that it
really leaves where you think it does.

## What was measured against 9Router

The proxy pool and the `strictProxy` flag do not exist in LiteLLM: they belong to 9Router, which
this stack chains to. On 9Router 0.6.5 (measured on 2026-12-25), with `strictProxy` on and the proxy
stopped, chat answered `503` and the provider saw no request. With the flag off, chat answered `200`
and went direct: nothing in the answer said so, and the only trace was
`[ProxyFetch] Proxy failed, falling back to direct` in the gateway's log. See the
[Egress Testing page of 9RTKSync](https://github.com/pathbit/9RTKSync/blob/main/docs/wiki/Egress-Testing.md).

**The LiteLLM result is above**, under *Pointing it at a real gateway*: v1.115.0,
measured on 2026-12-25 and again on 2026-12-26. Another version, or another way
of deploying it, is another measurement — the answer is worth more measured
than assumed.

So: **test the path that carries your traffic, not the one the dashboard offers
you.** They do not ask the same question.
