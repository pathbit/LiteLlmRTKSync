# Docker & Docker Compose Deployment Guide

English | [Português (Brasil)](Docker-Deployment-pt-BR.md) | [Español](Docker-Deployment-es.md)

Run **LiteLlmRTKSync** and **LiteLLM Proxy** with Docker and Docker Compose.

---

## 1. Official packages and image versions

Official multi-architecture Docker images (`linux/amd64` and `linux/arm64`) are published to the GitHub Container Registry (GHCR).

Use a numeric tag to pin a release or `:latest` to follow the newest stable release. Find the current release tag in the [latest GitHub Release](https://github.com/pathbit/LiteLlmRTKSync/releases/latest). To pin Compose, use the same numeric tag in its `image` field.

```bash
docker pull ghcr.io/pathbit/litellmrtksync:1.2.1
docker pull ghcr.io/pathbit/litellmrtksync:latest
docker buildx imagetools inspect ghcr.io/pathbit/litellmrtksync:1.2.1
```

The manifest lists `linux/amd64` and `linux/arm64`. Its `Digest` should match the value in the GitHub Release notes.

For rollback, pull the previously deployed numeric tag.

---

## Upgrading to 1.2.1

Version 1.2.1 updates the GitHub Actions that run tests and publish Docker images.

If you run 1.2.0, keep your configuration and data volumes. If you pin the image, set its
tag to `1.2.1`, then pull the new image and recreate the synchronizer.

---

## Upgrading to 1.2.0

1.2.0 renames files, identifiers, routes and tools to English. Old routes, form fields, query
parameters, tool flags and the compose profile `tunel` still work. What may need an action from you:

- **Run this once, in this order:** pull the new image, then recreate. With a tunnel, add
  `--profile tunnel` to the second command.

  ```bash
  docker compose -f docker-compose.example.yml pull litellmrtk-sync
  docker compose -f docker-compose.example.yml up -d --remove-orphans
  ```

  Without `pull`, Compose keeps running the cached `:latest`, still 1.1.0. If you pinned a numeric
  tag, change it to `1.2.0` first. The tunnel service is now `litellmrtk-tunnel`: `--remove-orphans`
  removes the one started under the old name, which would otherwise keep the proxy public.
- **Sign in again.** Open sessions end when the container restarts.
- **Log tags changed.** `[FALHA]` is now `[FAILURE]`, `[limite]` is `[limit]`, `[modelo · …]` is
  `[model · …]`, `[PAINEL]` is `[DASHBOARD]`, and warnings carry only the `[WARNING]` level instead
  of `[AVISO]`. `--status` prints `[INCOHERENT]`, `[UNCAPPED  ]` and `[ERROR]` instead of
  `[INCOERENTE]`, `[SEM TETO  ]` and `[ERRO]`. Update any alert or pipeline that searches for the
  old tags.
- **Renamed tools, with no shim:** `tools/popula_bancada` is now `tools/seed_test_bench.py`,
  `tools/registra_gateways` is `tools/register_gateways.py`, `tools/testa_saida_de_rede` is
  `tools/check_egress.sh` and `tools/valida_docs` is `tools/validate_docs.py`.
- **Test bench objects** are now named `bench-*`, and `seed_test_bench.py --check` counts only
  those. `--cleanup` removes both `bench-*` and `bancada-*`: run it before seeding again, or the old
  set stays beside the new one.
- **Log messages and command output are in English.** 1.1.0 wrote them in Portuguese: update
  alerts and scripts that match the text.
- **Failed sign-ins are logged twice,** in the new words and in the 1.1.0 ones
  (`[LOGIN] credential refused on the form, from …` and
  `[LOGIN] credencial recusada no formulário, de …`), so filters such as fail2ban keep matching.
  A filter that matches any `[LOGIN]` line counts each failure twice.
- **Language.** New installations start in English. An existing installation where nobody chose a
  language stays in Portuguese. An upgrade is recognised by the files 1.1.0
  left, which may be only its log: keep the data and log folders, or it can start in English.

---

## Upgrading to 1.1.0

What may need an action from you:

- **`LITELLM_UI_PASSWORD`** is now required in `.env`: it is the proxy UI password, which used to be `DASHBOARD_PASSWORD`.
- **Provider keys** are no longer handed to the proxy: a model that reads `os.environ/NAME` needs a `- NAME` line in the `environment` of the proxy service.
- **Pinned images**: the example compose runs `decolua/9router:0.6.5` and `headroom:0.46.0` instead of `latest`. If yours already runs a newer release, keep your tag.
- **Dashboard host name.** A dashboard reached by a name with a dot (`panel.example.com`) needs that name in `ALLOWED_HOSTS`. IP addresses, names without a dot and the single sign-on public address are still accepted.
- **Scripts that reuse a session cookie** must send `Origin` on their POSTs, and a password change made with a session asks for the current password. Scripts using Basic Auth need nothing.
- **Local login off** (single sign-on): Basic Auth accepts only the recovery credential, no longer the local password.
- **`/api/status`** answers `null`, not `0`, for what the last cycle could not count, and adds `lastCycleFailed`.

---

## 2. Quick Start with Standalone Docker

If you already have a LiteLLM proxy instance running on your host machine or network:

```bash
docker run -d \
  --name litellmrtk-sync \
  --restart unless-stopped \
  -p 127.0.0.1:9093:9090 \
  -v litellmrtksync_data:/app/data \
  -e LITELLM_URL=http://host.docker.internal:4000 \
  -e LITELLM_MASTER_KEY=sk-your-master-key \
  -e DASHBOARD_USER=admin \
  -e DASHBOARD_PASSWORD=your-secure-password \
  ghcr.io/pathbit/litellmrtksync:latest
```

`LITELLM_URL` is the address that serves LiteLLM's administrative API: the proxy, or the backend
on port `4001` when LiteLLM is deployed as separate gateway and backend. See
[Gateway Variants](Gateway-Variants.md).

---

## 3. Production Deployment with Docker Compose

The standard production setup runs LiteLLM (gateway proxy), PostgreSQL (state & storage), and LiteLlmRTKSync (synchronizer) on an isolated management network (`litellmrtksync-net`), plus a 9Router instance (`litellmrtk-9router`) and the external network `rtk-inference-net`, which must exist before `up`.

### Step 1: Initialize Configuration

```bash
cp .env.example .env
# Edit .env: POSTGRES_PASSWORD, INITIAL_PASSWORD, JWT_SECRET, LITELLM_MASTER_KEY, LITELLM_SALT_KEY, DASHBOARD_PASSWORD, LITELLM_UI_PASSWORD
```

### Step 2: Launch Stack

```bash
docker network inspect rtk-inference-net >/dev/null 2>&1 || docker network create rtk-inference-net
docker compose -f docker-compose.example.yml up -d
```

### Service Map and Port Allocation

| Service | Container Name | Internal Port | Host Published Port | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| **LiteLLM** | `litellmrtk-router` | `4000` | `127.0.0.1:8083` | OpenAI-compatible Gateway Proxy |
| **LiteLlmRTKSync** | `litellmrtk-sync` | `9090` | `127.0.0.1:9093` | Guardian Dashboard & Healthz |
| **PostgreSQL** | `litellmrtk-db` | `5432` | not published | LiteLLM state |
| **9Router** | `litellmrtk-9router` | `20128` | `127.0.0.1:8383` | Gateway this proxy chains to |
| **Headroom** *(optional)* | `litellmrtk-headroom` | `8787` | `127.0.0.1:8787` | Token Compression Proxy |

Dashboard access: **http://localhost:9093**

---

## 4. Headroom (optional)

Headroom is a proxy that compresses what your coding tool sends to LiteLLM. Start its profile and
point the tool at `http://127.0.0.1:8787/v1` with a LiteLLM virtual key:

```bash
docker compose -f docker-compose.example.yml --profile headroom up -d
```

---

## 5. Remote access

Ports are bound to `127.0.0.1`. Read [Remote Access](Remote-Access.md) before enabling either
profile: the tunnel puts the proxy's login screen, where a weak password hands over the whole
proxy, within anyone's reach.

```bash
# Cloudflare: without TUNNEL_TOKEN, a quick tunnel; `docker logs litellmrtk-tunnel` shows the address.
# With TUNNEL_TOKEN, set the tunnel's destination at Cloudflare to http://litellmrtk-router:4000
docker compose -f docker-compose.example.yml --profile tunnel up -d

# Tailscale: joins your tailnet with TS_AUTHKEY and publishes nothing on it
docker compose -f docker-compose.example.yml --profile tailnet up -d
```

Neither profile was run for this page.

---

## 6. Container Healthchecks & Monitoring

Verify the status of all services:

```bash
docker compose -f docker-compose.example.yml ps
```

The synchronizer exposes `/healthz` on port 9090 (host 9093):
- `OK` (HTTP 200): Synchronizer active and LiteLLM readable.
- `LITELLM_UNREACHABLE` (HTTP 503): the proxy does not answer, or it answers and its
  administrative API cannot be read. See [Troubleshooting](Troubleshooting.md).
