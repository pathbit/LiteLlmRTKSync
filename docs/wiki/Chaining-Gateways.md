# Chaining gateways: LiteLLM in front of 9Router and OmniRoute

English | [Português (Brasil)](Chaining-Gateways-pt-BR.md) | [Español](Chaining-Gateways-es.md)

9Router and OmniRoute are already routers. Each one picks an account and a final
provider on its own. So putting a third proxy in front of them only earns its
keep if it does something neither of them does — and the honest answer is that it
does nothing about routing at all. What it adds happens **before** the request
reaches a gateway.

This page is how the chain is built and how to *prove* it works. The commands and outputs below
were run against the stacks on 2026-09-13, and the 9Router half again on 2026-09-14.

---

## 0. This stack has its own 9Router

The stack runs its own gateway, `litellmrtk-9router` (`decolua/9router:0.6.5`), with its own volume
and key, so bringing up this stack alone gives a working chain.

| | port inside | port on host | belongs to |
|---|---|---|---|
| `litellmrtk-9router` | `20128` | `8383` | **this stack** |
| `litellmrtk-router` (LiteLLM) | `4000` | `8083` | this stack |
| `9rtk-router` | `20128` | `8081` | 9RTKSync |
| `omnirtk-router` | `20128` | `8082` | OmniRTKSync |

* Its `api_base` is `http://litellmrtk-9router:20128/v1`, resolved on this stack's own management
  network.
* The shared inference network (`rtk-inference-net`) is only how this proxy reaches a gateway in
  another stack, that is, OmniRoute. `litellmrtk-router` still declares it, so it must exist before
  an `up` (§3.1, §5.7).

`INITIAL_PASSWORD` and `JWT_SECRET` are required, with no default; `.env.example` lists them empty
in section 8.

---

## 1. Why chain at all

Without the chain, a caller has to know which gateway it wants, which port that
gateway lives on and which dialect it speaks. With it, there is one address, one
dialect and one credential, and the choice of gateway becomes a **model name**:

```
$ python3 tools/register_gateways.py --check
gateway models registered on this proxy:
  gateway-omniroute-granite
    model      = openai/openrouter/ibm-granite/granite-4.2-8b
    api_base   = http://omnirtk-router:20128/v1
    credential = gateway-cred-omniroute
    api_key in the response = no (expected)
  gateway-9router-gemini
    model      = openai/gemini/gemini-3.8-flash
    api_base   = http://litellmrtk-9router:20128/v1
    credential = gateway-cred-9router
    api_key in the response = no (expected)
```

Three things follow from that, and only the first is cosmetic:

* **One door.** Both gateways answer at `127.0.0.1:8083` under the LiteLLM key.
  The caller never holds `NINEROUTER_API_KEY` or `OMNIROUTE_API_KEY` — the proxy
  holds them, encrypted under `LITELLM_SALT_KEY`.
* **Keys, teams and caps.** A gateway key is one credential with one set of
  limits. In front of it, LiteLLM issues per-team keys whose limits are checked
  for coherence — see [Rate Limit Coherence](Rate-Limit-Coherence.md). That is the
  capability the gateways simply do not have.
* **Accounting across both.** Spend and rate counters live in one place instead
  of one per gateway.

What the chain does **not** give you for free is failover. It is a LiteLLM
feature, but nothing configures it here, and the proxy says so itself when a
gateway is down: `Available Model Group Fallbacks=None`. Treat a chained model as
a single point of failure until you declare a fallback group.

## 2. Why two networks, and never one

Each stack owns a **management** network — its synchronizer, its database, its
gateway. Gateways that must be reached *across* stacks additionally share a
second, **inference** network:

```
$ docker network inspect rtk-inference-net --format '{{range .Containers}}{{.Name}} {{end}}'
omnirtk-router 9rtk-router litellmrtk-router
```

Only routers join it. The synchronizers stay out, because they have no business
on the inference path — and so does `litellmrtk-9router`: it is a
member of this stack, so it is reached at home and putting it on a shared network
would only expose it to the neighbours for nothing.

**The inference network exists so traffic can pass between stacks.** Without it
the proxy cannot even name a gateway that lives elsewhere; with it, the service
name resolves:

```
$ docker exec litellmrtk-router python3 -c "..."
  RESOLVE     9rtk-router -> 172.24.0.2
  RESOLVE     omnirtk-router -> 172.24.0.3
  RESOLVE     litellmrtk-db -> 172.22.0.2
```

(Docker reallocates subnets when networks are recreated: compare the network names, not the
addresses.)

**The 9Router chain runs on the management network.** Measured on 2026-09-14:

```
$ docker exec litellmrtk-router python -c "..."
resolve litellmrtk-9router -> 172.24.0.5
GET http://litellmrtk-9router:20128/api/health -> 200 {"ok":true}

$ docker inspect litellmrtk-9router --format '{{json .NetworkSettings.Networks}}'
litellmrtksync-net 172.24.0.5        # and only this one
```

That is also why `api_base` is `http://litellmrtk-9router:20128/v1` and never
`http://127.0.0.1:8383`. Inside the proxy container, loopback is the proxy.

**The management network keeps each stack's names to itself.** On the Docker default network the
same short name can resolve to another stack, and nobody can tell which gateway a dashboard
reached. With one network per stack:

```
$ docker exec 9rtk-sync getent hosts <name>
  resolves    9rtk-router
  unresolved  omnirtk-router (rc=2)
  unresolved  litellmrtk-router (rc=2)
```

Each synchronizer sees its own gateway and no other. **Delete the management
network, put everything on one, and the ambiguity comes straight back.**

### Say what this isolation is, and what it is not

It is isolation **by name**, not by route. Measured from a synchronizer, by IP
rather than by hostname:

```
$ docker exec 9rtk-sync python3 -c "..."
  REACHES  omnirtk-router management  172.21.0.2 20128
  blocked  omnirtk-router inference   172.24.0.3 20128 ( TimeoutError )
```

The management address answers; the inference address times out. Note which way
round that is — **the shared network is the one that blocks.** It adds a name,
not a path: publishing a port already opens a container to other bridges, whatever
the networks.

So the split is a correctness boundary against *accidents* — a dashboard that would
otherwise resolve the wrong gateway — and it is not a security boundary against
someone who uses an IP on purpose. Both routers
publish only on `127.0.0.1`, which is what keeps this off the machine's network.

## 3. The procedure, from zero

### 3.1 Create the shared network first

`litellmrtk-router` declares it, but only to reach **OmniRoute**. If OmniRoute is not in your picture, the 9Router chain
in this stack works without any of it.

It is declared `external: true` in all three composes, on purpose: shared by three
stacks, owned by none, so any stack may start first and stopping one never takes
the network with it. The price is that it has to exist **before** the first `up`.
All three repositories have the target:

```bash
make inference-network      # in 9RTKSync, OmniRTKSync and LiteLlmRTKSync
```

```
network rtk-inference-net ready.
```

It is idempotent — running it again prints the same line and creates nothing. The
raw equivalent, if you are not using the Makefile:

```bash
docker network create rtk-inference-net
```

`make setup` runs it too.

### 3.2 Bring up the stack

```bash
docker compose -f docker-compose.example.yml --env-file .env up -d
```

This one command gives you the whole chain — proxy, database, **9Router** and
synchronizer. Bring up the OmniRTKSync stack too only if you want the OmniRoute
leg.

Before it runs, fill `INITIAL_PASSWORD` and `JWT_SECRET` in `.env`. They have no
default on purpose, and the refusal names the variable, never a value:

```
$ docker compose -f docker-compose.example.yml config -q
error while interpolating services.litellmrtk-9router.environment.[]: required
variable INITIAL_PASSWORD is missing a value: set INITIAL_PASSWORD in .env
error while interpolating services.litellmrtk-9router.environment.[]: required
variable JWT_SECRET is missing a value: set JWT_SECRET in .env (openssl rand -hex 32)
```

With both filled, the gateway comes up and reports healthy on its own
`/api/health` — not on `/dashboard`, which answers `307` and would let a gateway
that only knows how to redirect pass as healthy:

```
$ docker ps --filter name=litellmrtk-9router
litellmrtk-9router  decolua/9router:0.6.5  127.0.0.1:8383->20128/tcp  Up 11 seconds (healthy)

$ curl -s http://127.0.0.1:8383/api/health
{"ok":true}
```

### 3.3 Register at least one account in each gateway

A freshly installed gateway routes nothing, because it has no account to route
*to*, and the model ids in the next step will not exist. This is done in each
gateway's own dashboard (`127.0.0.1:8383` for this stack's 9Router, `127.0.0.1:8082`
for OmniRoute).

The 9Router log names the account in use on every request, as `ACC:<account>` —
which is what makes the proof in §4 identify the *instance*, not just the image.

Measured on a freshly created `litellmrtk-9router`. Dashboard session first (`POST /api/auth/login` with
`INITIAL_PASSWORD`, session comes back in the `auth_token` cookie), then
the gateway's own `POST /api/providers` with
`{"provider","authType","name","apiKey",...}` — the key field is called `apiKey`:

```
dashboard login -> HTTP 200; cookies: ['auth_token']
providers already registered: (none)
gemini account created -> HTTP 201; key AQ.Ab8*** (len=53)
```

### 3.4 Emit one key per gateway

Each gateway validates its key against its own local database. They are not
interchangeable, which is why there are two variables. 9Router 0.6.5 answered the
proxy `401` without its key; OmniRoute 3.8.56 served chat without one while
`REQUIRE_API_KEY` was `false` (§5.3). Its example compose sets `true`. This is the
only manual step in the whole path, so it is worth being precise about it.

The key routes need a **dashboard session cookie**, not a bearer header:

```
$ curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8383/api/keys   -> 401
$ curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8082/api/keys   -> 401
```

The session comes from the gateway's own `POST /api/auth/login`, with the password
in the body; on the gateway it arrives back as a cookie named `auth_token`:

```
gateway 9rtk-router (127.0.0.1:8081)
POST /api/auth/login -> HTTP 200 | body: {"success":true,"mustChangePassword":false}
session cookies received: ['auth_token']
```

With that cookie, the gateway's `GET /api/keys` lists what exists, and the key
value lives in a field called `key` — measured against the 9Router:

```
gateway 9rtk-router (127.0.0.1:8081)
GET /api/keys WITH session -> HTTP 200 | keys: 2
   id=ddc65e6b…  name='Default Key'     fields=['createdAt','id','isActive','key','machineId','name']
   id=487eb9dd…  name='litellm-bridge'  fields=['createdAt','id','isActive','key','machineId','name']
```

On that same gateway session, creating one is `POST /api/keys` with
`{"name": "litellm-bridge"}`; the dashboard does the same thing. Measured on
`litellmrtk-9router`:

```
key 'litellm-bridge' created -> HTTP 201
key value: sk-0fe*** (len=35)
NINEROUTER_API_KEY written to .env (gitignored)
```

Write the value into `LiteLlmRTKSync/.env` **in the same step** you create it:

```
NINEROUTER_API_KEY=sk-...
OMNIROUTE_API_KEY=sk-...
```

Do it with a script that reads and writes the file, not with `sed` on the command
line — an argument lands in `ps` and in shell history.

Not checked here: whether the OmniRoute dashboard shows the key value only once. When in
doubt, save it to `.env` before closing the screen.

### 3.5 Find a model id that the gateway actually serves

List the catalog with the key you just emitted:

```
9Router    /v1/models WITH key -> HTTP 200  bytes=18751
OmniRoute  /v1/models WITH key -> HTTP 200  bytes=683123
```

A gateway with exactly one account has a catalog to match, which makes the
point better than a large one does — this is `litellmrtk-9router` right after the
single Gemini account of §3.3:

```
GET /v1/models -> 200 | models: 8
with 'flash' in the id: ['gemini/gemini-3.8-flash', 'gemini/gemini-3.7-flash', ...]
```

Do not stop there. See §5.1 — being in the catalog does not mean being served.

### 3.6 Register the gateways as providers

```bash
python3 tools/register_gateways.py
```

On a clean install, where neither the credential nor the model exists yet:

```
[9router] → http://litellmrtk-9router:20128/v1
  key NINEROUTER_API_KEY = sk-0fe*** (len=35)
  + credential 'gateway-cred-9router' created from NINEROUTER_API_KEY
  + model 'gateway-9router-gemini' created → openai/gemini/gemini-3.8-flash

[omniroute] → http://omnirtk-router:20128/v1
  key OMNIROUTE_API_KEY = sk-cf2*** (len=35)
  + credential 'gateway-cred-omniroute' created from OMNIROUTE_API_KEY
  + model 'gateway-omniroute-granite' created → openai/openrouter/ibm-granite/granite-4.2-8b

2 model(s) created in this run.
```

It reads both keys from the environment, never from `argv` — a command-line argument shows up in
`ps` and in shell history — and it never prints a value, only prefix and length. It is safe to run
again: it creates no second model, refreshes each credential with the current key, and recreates a
model whose `api_base` changed. `--dry-run` shows what it would do, and `--check` what is
registered.

## 4. How to test — and which proof actually counts

```bash
python3 tools/register_gateways.py --probe
```

For each gateway it checks the key against `/v1/models`, makes one chat call and prints the command
that shows the trace in that gateway's log. **That output is not the proof.** It is the prompt to
go and find it.

### The proof that does not count

A pretty answer from LiteLLM only tells you that *something* answered. It cannot,
by itself, rule out a cached reply, a fallback to another provider, or a second
deployment under the same name. And on OmniRoute it is much weaker than it looks —
see §5.2, where a call with **no key at all** returns HTTP 200.

### The proof that counts: the line in the gateway's own log

Send a unique nonce, note the host clock in UTC, then read the gateway log with
`docker logs -t`. The in-app stamp is the container's timezone; only `-t` gives
you something comparable.

**The sharpest version of this test** shows the stack is self-sufficient: run the call, then grep
the *same* window in both 9Routers. Measured 2026-09-14, window opening at `01:04:01Z`:

```
$ python3 tools/register_gateways.py --probe
[9router] calling 'gateway-9router-gemini' …
  ✓ credential accepted by the gateway (/v1/models)
  ✓ HTTP 200 · content: 'PROOF-9ROUTER'
    check on the gateway:  docker logs litellmrtk-9router --since 2m | tail -20

$ docker logs -t litellmrtk-9router --since 3m | grep -iE "gemini|DONE"
2026-09-14T01:04:01.927Z [01:04:01] 🟢 ▶ POST gemini/gemini-3.8-flash → gemini/gemini-3.8-flash
                                    · FMT: openai→gemini · 1 MSG · ACC:Google AI Studio (LiteLlmRTKSync)
2026-09-14T01:04:03.306Z [01:04:03] 🟢 📊 DONE 1405ms · IN 15 · OUT 6

$ docker logs -t 9rtk-router --since 3m | grep -iE "gemini|DONE"
(nothing)
```

Three things make that conclusive. The **timestamp** matches to the tenth of a
second. The **account name** is `Google AI Studio (LiteLlmRTKSync)` — the one
created in §3.3, in *this* stack's gateway and nowhere else. And the neighbour's
log is **empty in the same window**, which is what rules out the answer having
come from the neighbour.

The proxy says the same thing in a header, which is cheaper to check than a log:

```
x-litellm-model-api-base: http://litellmrtk-9router:20128/v1
x-litellm-model-id: gateway-9router-gemini
content: 'PROOF-HEADER'
```

Without a unique account name, match three independent things between the proxy's answer and the
gateway's log line: the timestamp, the duration and the token count.

On OmniRoute the log carries the id of the key instead:

```
$ docker logs -t omnirtk-router --since 3m | grep -iE "apiKeyId|POST /v1/chat"
2026-09-13T20:04:07.123211341Z [SKILLS_INJECTION] {"apiKeyId":"11e94a34-efa5-4b9c-8c84-3e8c243633df",...}
2026-09-13T20:04:07.136928716Z ... "msg":"📥 POST /v1/chat/completions | openrouter/ibm-granite/granite-4.2-8b | 1 msgs"
```

That `apiKeyId` is the key created for this bridge. It is the only thing on
OmniRoute that proves the credential was used.

### The decisive test: take the gateway away

If the answer survives the gateway being down, it never came from the gateway. Stop it
(`docker stop litellmrtk-9router`), call again, then start it. With the gateway of the chain stopped,
the call returned `HTTP=500` after 26.016 s with `Available Model Group Fallbacks=None`: the answer was
gone, and nothing served it in silence. Note the **26 seconds**: a chained call that seems to hang is
often a gateway that is down, not a slow model.

## 5. What goes wrong, and what you will actually see

### 5.1 A model id in the catalog is not a model the gateway serves

This is the trap most worth knowing. OmniRoute's catalog announces 1749 ids, and
`groq/llama-3.3-70b-versatile` is one of them:

```
total ids in the catalog: 1749
contains 'groq/llama-3.3-70b-versatile'? True
```

Ask for it on the inference path and it is refused — with or without a valid key:

```
groq/llama-3.3-70b-versatile -> HTTP 400
{"error":{"message":"Model 'llama-3.3-70b-versatile' is not available in the
 active live catalog for provider 'groq'.","code":"bad_request"}}
```

Announcement and service are two different lists. **Always send one real call to
an id before pinning it.** `openrouter/ibm-granite/granite-4.2-8b` was chosen here
because it answered three out of three times, exactly.

### 5.2 On OmniRoute, HTTP 200 does not mean your key worked

9Router rejects an anonymous or wrong key on the chat path:

```
9router  /v1/chat/completions  no key      -> 401 {"error":"API key required for remote API access"}
9router  /v1/chat/completions  BOGUS key   -> 401
```

OmniRoute, with `REQUIRE_API_KEY=false`, does not — inference is open:

```
omniroute /v1/chat/completions no key -> HTTP 200
```

Measured in a clean log window, one keyless call leaves a request line and **no
credential trace at all**:

```
  baseline (empty window) POST chat: 0
  omniroute no key -> HTTP 200
  POST chat in the window : 1
  apiKeyId in the window  : 0
```

So a successful chat call says nothing about `OMNIROUTE_API_KEY`: empty, wrong or revoked, it
still answers 200, and the only sign is the missing `apiKeyId`. That is why `--probe` asks
`/v1/models` before it chats.

**The endpoint that does prove the key is `/v1/models`**, and it behaves the same
on both gateways:

```
9router   /v1/models no key -> 401      BOGUS key -> 401      the key -> 200
omniroute /v1/models no key -> 401      BOGUS key -> 401      the key -> 200
```

Use that, not a chat call, whenever the question is "is this key good?".

### 5.3 `REQUIRE_API_KEY=false`: nothing on 9Router, no key needed on OmniRoute

The flag reads like permission to skip the key. On 9Router it is not, and on 0.6.5
it is nothing at all: the variable changed no answer. A neighbour on a Docker network was taken for remote on the paths the proxy
calls and answered `401` without a valid key in every state of the gateway's
settings. The message says so — *remote*:

```
401  {"error":"API key required for remote API access"}
```

The proxy reaches the gateway as a container neighbour, so it is always remote and
always needs a key, whatever that flag says. What exists is the gateway's own
`Require API key` setting, on in a fresh volume. Leave it on: with it off, chat was
served without a key on the gateway's own loopback.

On OmniRoute the variable is real, unless the same flag was saved in the gateway's
database, which wins over it. On 3.8.56, with `REQUIRE_API_KEY=false`, chat was
served to a neighbour container with no key, and with an invalid one, while
`/v1/models`, with the gateway's login on as it starts, went on answering `401`.
The proxy presents its key either way, but every other container on the shared
network reaches that gateway too: make it require the key. How to, and both
measurements, are in the Remote Access pages of
[9RTKSync](https://github.com/pathbit/9RTKSync/blob/main/docs/wiki/Remote-Access.md)
and [OmniRTKSync](https://github.com/pathbit/OmniRTKSync/blob/main/docs/wiki/Remote-Access.md).

### 5.4 A rotated key reaches the proxy only when you run the script again

The proxy keeps its own encrypted copy of each gateway key. Change the key (by hand, or because
`docker compose down -v` destroyed the gateway's database and you issued a new one) and the proxy
keeps sending the old one: 9Router answers 401; OmniRoute, per §5.2, may not complain at all. Put the
new value in `.env`, export it and run `register_gateways.py` again: it recreates the credential. Then
check with `/v1/models`.

### 5.5 Renaming a model leaves the old one registered

The script finds a model by its name and uses that name as `model_info.id`. Rename a model in the
script and the new one is added while the old one stays. Delete the old one with
`POST /model/delete` and `{"id": "<old name>"}`.

### 5.6 `max_tokens` is a budget that reasoning eats first

A reasoning model spends the output budget thinking before it writes anything. At
40 tokens the answer came back **empty**, which reads exactly like a broken
integration and is not one:

```
max_tokens=40   HTTP 200 finish=length  content=''
                reasoning_tokens=41
max_tokens=200  HTTP 200 finish=stop    content='PROOF-OMNIROUTE'
                reasoning_tokens=86  completion_tokens=96
```

Empty `content` together with `finish_reason: length` means the budget ran out
during reasoning. Raise `max_tokens`; the transport was never the problem.

### 5.7 On a clean clone, every `up` fails until the network exists

The network is `external: true` in all three stacks, so `docker compose up` stops with
`network rtk-inference-net declared as external, but could not be found`. Run
`make inference-network` (§3.1) first. If you drop the OmniRoute leg, you can drop the declaration
from `litellmrtk-router`, and this failure goes with it.

### 5.8 A combo model makes a bad test

OmniRoute's `auto/best-fast` lets the gateway choose the account and provider,
which is the right thing in production and the wrong thing in a test. Four
identical calls, same prompt, same parameters:

```
1) served=inference-net/schematron-v2-turbo  finish=stop  content='{\n  "result": "PROOF-OMNIROUTE"\n}'
2) served=inference-net/schematron-v2-turbo  finish=stop  content='PROOF-OMNIROUTE'
3) served=inference-net/schematron-v2-turbo  finish=stop  content='PROOF-OMNIROUTE'
4) served=inference-net/schematron-v2-turbo  finish=stop  content='**Result:**  \nThe provided text contains no information that matches the re…'
```

The combo resolved to an **extraction** model every time, and even so only two of
the four answers matched exactly — one arrived wrapped in JSON, one was an
extraction-style refusal. A test that fails that way is not measuring the
integration, it is measuring the draw, and it produces false negatives (right
transport, different text) as easily as false positives. Register a concrete id
for testing, and use the combo for real traffic.
