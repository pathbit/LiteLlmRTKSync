# Remote access: tunnel, Tailscale and what must come first

English | [Português (Brasil)](Remote-Access-pt-BR.md) | [Español](Remote-Access-es.md)

Reaching the gateway from another machine — your laptop away from home, a
teammate, a phone — has three usual answers. They differ in who can reach you,
and the order in which you turn things on decides whether that is safe.

> **This page is about getting IN.** Sending traffic OUT through a chosen
> address, so each account has its own source IP, is a different problem with a
> different answer — see [Egress Testing](Egress-Testing.md).
> Tailscale appears in both pages doing two unrelated jobs.

---

## Read this before enabling anything

LiteLLM has no dashboard-login flag to switch on. What follows was measured on
LiteLLM 1.115.0, started with the variables the example compose gives it, from
a second container on the proxy's network:

- Without a key, and with an invalid one, every inference route and every
  administrative route tried answered `401`.
- A virtual key got chat, responses, embeddings and messages served. It also
  read `/model/info` (model names and the upstream address) and `/health`,
  which made the proxy call the upstream. The routes that list or create keys,
  users, teams, credentials and configuration refused it. Limited to one model,
  it still got through the proxy's `/mistral` pass-through route: with
  `MISTRAL_API_KEY` in the proxy's environment (the example compose does not put
  it there), a request whose body named no model, and a `GET`, were forwarded
  with that provider key (the provider's address was pointed at a fake upstream
  for this). A body that named another model got `403`.
- The master key was accepted on the inference routes as well as on the
  administrative ones.

A master key that opens everything is **safe while the port is bound to
`127.0.0.1`**, which is how every compose here publishes it: only your own
machine can reach it.

The moment you expose the gateway, that reasoning inverts. Two things make this
sharper than it looks:

1. **The master key is the entire keyring.** It issues virtual keys, reads every
   team, budget and model, and registers new ones. So it stays on the host, and
   every tool gets a virtual key of its own — a virtual key you can revoke is the
   difference between an incident and a rotation.
2. **The proxy's own UI is a second way in.** With `UI_USERNAME` and
   `UI_PASSWORD` unset, the login accepted the user `admin` with
   `LITELLM_MASTER_KEY` as the password. With both set it refused the master
   key, under `admin` and under the configured user, and accepted only the
   configured pair. Either way a successful login returned a token carrying a
   key with the role `proxy_admin`: that key listed and created keys,
   registered a model, changed configuration and got chat served. It is issued
   to expire 24 hours after the login, and a proxy restarted with a different
   `UI_PASSWORD` still accepted it. So the UI password administers the whole
   installation too, and on a public URL it is typed into a form anyone can
   reach. The example compose fills the two variables from `DASHBOARD_USER` and
   `LITELLM_UI_PASSWORD`, so the dashboard's password does not open the proxy.

The login counts wrong passwords. After six in a row for one user name from one
address it answered `429` with `Retry-After: 300` to that user name from that
address, the right password included, until five minutes had passed. Another
address still got in, the master key over the API was not affected, and
`X-Forwarded-For` did not change which address was counted. Through a relay
that forwarded connections to the proxy, as a tunnel or a reverse proxy does,
every client arrived with the relay's address: six wrong passwords from one
client got `429` for another client that sent the right one.

So the order is not a preference:

```
1. a LITELLM_MASTER_KEY that is long and random — not a word you chose
2. UI_USERNAME and UI_PASSWORD set, the password as random as the master key
3. a virtual key per tool, so the master key never leaves the host
4. only then, the tunnel or Tailscale
```

LiteLLM 1.115.0 refused to start with no master key, with an empty one and with
`sk-1234`. It started with a five-letter word as the master key, so the strength
of what you choose in steps 1 and 2 is yours to check.

This stack also runs a 9Router of its own (`litellmrtk-9router`, image
`decolua/9router:0.6.5`, published on `127.0.0.1:8383`), on the same Docker
network as the tunnel and tailnet containers. Do not point any of the options
below at it: over the network only the proxy needs to reach it, and you use its
dashboard on `127.0.0.1:8383`. What follows was measured on 9Router 0.6.5, for
the [Remote Access page of 9RTKSync](https://github.com/pathbit/9RTKSync/blob/main/docs/wiki/Remote-Access.md);
the 9Router of this stack was not started in the tests of this page. On that
version the variables `REQUIRE_LOGIN` and `REQUIRE_API_KEY` change nothing. What
protected it was its login password (the `INITIAL_PASSWORD` value
until you store one in its Profile page, which then replaces it) and its own
`Require login` and `Require API key` settings, both on in a fresh volume; with
either one off, a client that reached it could spend its accounts.

---

## Run them as Compose profiles

The example compose declares the tunnel and the tailnet as optional services, so they start and stop
with the rest and leave a trace in a file. Neither profile was run for this page: what follows
describes what the compose declares.

```bash
docker compose -f docker-compose.example.yml --profile tunnel up -d    # public URL through Cloudflare
docker compose -f docker-compose.example.yml --profile tailnet up -d   # your tailnet only
```

Without `--profile` neither starts. Follow the order above first.

**Cloudflare.** Without `TUNNEL_TOKEN` in `.env` the service runs `cloudflared` with
`--url http://litellmrtk-router:4000`, a quick tunnel to the proxy, and the address is in the log:

```bash
docker logs litellmrtk-tunnel 2>&1 | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com'
```

That address is new on every start and public to whoever has it: good for a demo, not for daily
use. With `TUNNEL_TOKEN` (a named tunnel created at Cloudflare) the compose runs
`cloudflared tunnel run`, and the destination is the one configured in the tunnel (from the tunnel
container the proxy is `http://litellmrtk-router:4000`). The address is then stable, and you can put
Cloudflare Access in front, configured at Cloudflare, which authenticates before the request reaches
the gateway. This mode was not run against Cloudflare here.

**Tailscale.** Create an ephemeral key at <https://login.tailscale.com/admin/settings/keys>, so the
node leaves your tailnet when the container dies, put it in `.env` as `TS_AUTHKEY`, start the
profile and read the node's name:

```bash
docker exec litellmrtk-tailnet tailscale status
```

The node `litellmrtk` joins the tailnet and publishes neither the proxy nor the dashboard. To have
an address on it, use [Option 2](#option-2--tailscale-the-one-to-prefer).

---

## Option 1 — Cloudflare tunnel

LiteLLM 1.115.0 has no tunnel feature of its own: no such route, nothing in its admin UI, and no
`cloudflared` in its image. Use the [compose profile](#run-them-as-compose-profiles), or run
`cloudflared` yourself against the published port:

```bash
cloudflared tunnel --url http://127.0.0.1:8083
```

It prints a public `https://…trycloudflare.com` address that reaches your
gateway without opening any port on your router. No tunnel was started for this
page, by hand or by the profile: that is what `cloudflared` documents.

**When it fits:** you need a URL reachable from anywhere, including devices you
do not control, and you accept that the address is public to whoever has it.

**What to know:**

- The URL is **public**. There is no allow-list — the only thing between the
  internet and your accounts is the master key, the virtual keys and the UI
  password.
- The address changes every time the tunnel is re-enabled, unless you bring your
  own named Cloudflare tunnel.
- Nothing checks the ordering above for you. Whether the tunnel is a command or
  a profile you start yourself, no screen will refuse to open it while the
  master key or the UI password is weak. Set them first and the question does
  not arise.

---

## Option 2 — Tailscale (the one to prefer)

Your machine joins your private tailnet and the gateway becomes reachable at a
`100.x.y.z` address, or at a MagicDNS name like `http://your-host:8083`.

**When it fits:** almost always. Only devices you enrolled in your tailnet can
reach the gateway — the address is not public, and there is nothing for a
stranger to find.

**Setting it up by hand.** LiteLLM 1.115.0 has no Tailscale feature, and neither
has this synchronizer's dashboard. The example compose's `tailnet` profile only
joins a node to your tailnet, publishing nothing there, and was not run here (see
[Run them as Compose profiles](#run-them-as-compose-profiles)), so these
steps are the ones that give you an address:

```bash
# 1. On the host that runs the gateway
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up

# 2. Find the address it received
tailscale ip -4        # e.g. 100.101.102.103

# 3. Publish the gateway on the tailnet interface instead of loopback
#    (in the compose, replace 127.0.0.1 with the tailnet address)
ports:
  - "100.101.102.103:8083:4000"

# 4. From another device already in the tailnet (without the key: 401)
curl -H "Authorization: Bearer <a virtual key>" http://100.101.102.103:8083/v1/models
```

Binding to the tailnet address rather than `0.0.0.0` matters: `0.0.0.0` also
exposes the gateway to the local network — the café Wi-Fi, the office VLAN —
which is exactly what you were avoiding.

**MagicDNS** makes this readable: with it on, `http://your-host:8083` works from
any device in the tailnet, and the address survives a change of IP.

---

## Option 3 — your own reverse proxy

A VPS with Caddy or nginx in front, TLS terminated there, Basic Auth or mTLS on
top. More work, and the only option that lets you put your own authentication
layer in front of the gateway instead of relying on its keys.

Worth it when several people share one gateway and you want access logs and
revocation per person — neither of which a shared master key gives you.

---

## Which one

| | Tunnel | Tailscale | Reverse proxy |
| :--- | :--- | :--- | :--- |
| Who can reach it | anyone with the URL | only your tailnet | whoever you let through |
| Setup | one command | 3 commands | real work |
| Stable address | no (unless named) | yes (MagicDNS) | yes |
| In the example compose | profile `tunnel` | profile `tailnet` (publishes nothing) | — |
| Sensible default | for a one-off demo | **for everyday use** | shared or audited setups |

---

## After exposing it, check what you exposed

```bash
# From another device, WITHOUT credentials — both should refuse
curl -si https://<your-address>/v1/models | head -1     # expect 401
curl -si https://<your-address>/key/list  | head -1     # expect 401

# The synchronizer dashboard should not be exposed at all
curl -si -m 10 http://<your-address>:9093/ | head -1    # expect no output
```

On LiteLLM 1.115.0, after the four steps above, the first two answered `401`,
and so did chat, the other inference routes and the routes that read or change
keys, models and configuration. The second check asks an administrative route
because `/` answered `200` with the API reference page on that same proxy,
neither `401` nor a login page. Neither check says whether the master key or
the UI password is strong: the first answered `401` on a proxy whose master key
was a five-letter word.

That proxy still answered some routes to anyone, among them: the API reference
at `/` and `/swagger`, its OpenAPI document and `/routes` (every route it has),
the admin UI and its login page under `/ui`, `/get/ui_settings`,
`/health/liveliness`, `/health/readiness`, `/mcp/docs`, and a set of `/public`
and `/.well-known` routes. Three `POST` routes of the proxy answered `200`
without a key as well: `/register`, `/sso/cli/start` and
`/api/event_logging/batch`. From them a visitor learns that this is LiteLLM, its
version (`/public/model_hub/info`) and whether single sign-on is configured.
`/public/litellm_model_cost_map` listed, among its built-in entries, the
upstream identifier of each model we had registered and the internal id the
proxy gave it. The name that model has on the proxy, the upstream address, the
keys and the passwords came back in none of the answers.

The dashboard check uses `http://` because the dashboard speaks plain HTTP: over
`https://` its port completed no TLS handshake, so that form of the check cannot
tell a reachable dashboard from a closed port. Reachable, it answers
`HTTP/1.0 401 Unauthorized`, or `421` to a name that is not in `ALLOWED_HOSTS`.

The dashboard of this synchronizer has no reason to leave the machine: it reads the
proxy's administrative API and shows credentials' health. Keep its port on
`127.0.0.1`. The `tunnel` profile, without `TUNNEL_TOKEN`, points at the proxy
and not at the dashboard; the dashboard only needs a stable public address for
[single sign-on](Single-Sign-On.md).

If you expose it anyway, the login is prepared for it: its own form with a
session cookie, a cap of ten attempts per address every five minutes
(**429** with `Retry-After`), a wait that doubles on each failure and a click
challenge on the form, which after three failures no client can leave out. The
form, the Basic Auth that scripts use and single sign-on each have their own window of ten. Each
refused credential leaves a `[LOGIN]` line in the log with the address, never the
user or the password.

Once an address fills a window, that door answers **429** to everything that
comes from it, the right password and the recovery credential included, until
fewer than ten of its attempts are less than five minutes old. A refused attempt is not counted. A session
that is already open keeps working. Behind a reverse proxy every visitor arrives
with the proxy's address: list the proxy in `TRUSTED_PROXIES` and the dashboard
counts the address the proxy declares in `X-Forwarded-For`.

A proxy has two more things to do. If it terminates TLS, have it send
`X-Forwarded-Proto: https`: without it the session cookie goes out without
`Secure`, unless single sign-on is on and the request arrives with the `Host`
of its public address. And the dashboard only answers to names it knows: put the
public name in `ALLOWED_HOSTS`, or it answers **421** (IP addresses, names
without a dot and the single sign-on public address are accepted already).
