# Installation

Two supported paths: Docker Compose alongside your LiteLLM proxy, or a local virtual environment
for development. Both need the same two things — the proxy's address and its master key.
In a LiteLLM deployment split into gateway and backend, the address is the backend's, port `4001`;
[Gateway Variants](Gateway-Variants.md) lists what works and what does not.
For a complete guide covering Docker run, Compose, Headroom, Caveman, Tunnel, and Tailscale, see [Docker Deployment](Docker-Deployment.md).

---

## Quick start

[Português (Brasil)](https://github.com/pathbit/LiteLlmRTKSync/blob/main/README.md#início-rápido) · [Español](#inicio-rápido)

- For Docker deployment, install [Docker with Compose](https://docs.docker.com/compose/install/). The official images support `linux/amd64` and `linux/arm64`.
- When connecting to an existing gateway, have [LiteLLM Proxy](https://docs.litellm.ai/docs/proxy/quick_start) running and accessible to the synchronizer.
- For local development, install [Python 3.10 or later](https://www.python.org/downloads/) and use a virtual environment. Install [Git](https://git-scm.com/downloads) to clone the repository.
- For the optional agent tools, install [Node.js 24 LTS or later](https://nodejs.org/en/download) and follow the [agent tools quick start](https://github.com/pathbit/LiteLlmRTKSync/blob/main/docs/agent-tools.en.md).

1. Clone the repository with `git clone https://github.com/pathbit/LiteLlmRTKSync.git`.
2. From the repository root, copy [`.env.example`](https://github.com/pathbit/LiteLlmRTKSync/blob/main/.env.example) to `.env` and fill in `POSTGRES_PASSWORD`, `INITIAL_PASSWORD`, `JWT_SECRET`, `LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`, `DASHBOARD_PASSWORD` and `LITELLM_UI_PASSWORD` (the password of the proxy's own UI). Sign in to the dashboard with the username and password set in `.env`.
3. Check the shared network with `docker network inspect rtk-inference-net`. If it is missing, create it once with `docker network create rtk-inference-net`.
4. Validate the configuration and start the services with the [versioned Compose file](https://github.com/pathbit/LiteLlmRTKSync/blob/main/docker-compose.example.yml).

```bash
docker compose --env-file .env -f docker-compose.example.yml config --quiet
docker compose --env-file .env -f docker-compose.example.yml up -d
```

The first command should exit successfully. After startup, open the dashboard at `http://127.0.0.1:9093`. The `/healthz` endpoint should return HTTP 200 once LiteLLM Proxy is ready and reachable by the synchronizer.

**Agent tools guides.** [English](https://github.com/pathbit/LiteLlmRTKSync/blob/main/docs/agent-tools.en.md) · [Português (Brasil)](https://github.com/pathbit/LiteLlmRTKSync/blob/main/docs/agent-tools.md) · [Español](https://github.com/pathbit/LiteLlmRTKSync/blob/main/docs/agent-tools.es.md)

## Inicio rápido

[Português (Brasil)](https://github.com/pathbit/LiteLlmRTKSync/blob/main/README.md#início-rápido) · [English](#quick-start)

- Para desplegar con Docker, instala [Docker con Compose](https://docs.docker.com/compose/install/). Las imágenes oficiales admiten `linux/amd64` y `linux/arm64`.
- Si te conectas a un gateway existente, mantén LiteLLM Proxy en ejecución y accesible para el sincronizador.
- Para desarrollar en local, instala [Python 3.10 o posterior](https://www.python.org/downloads/) y usa un entorno virtual. Instala [Git](https://git-scm.com/downloads) para clonar el repositorio.
- Para las herramientas opcionales de agentes, instala [Node.js 24 LTS o posterior](https://nodejs.org/es/download) y sigue la [guía de inicio para agentes](https://github.com/pathbit/LiteLlmRTKSync/blob/main/docs/agent-tools.es.md).

1. Clona el repositorio con `git clone https://github.com/pathbit/LiteLlmRTKSync.git`.
2. Desde la raíz del repositorio, copia [`.env.example`](https://github.com/pathbit/LiteLlmRTKSync/blob/main/.env.example) a `.env` y completa `POSTGRES_PASSWORD`, `INITIAL_PASSWORD`, `JWT_SECRET`, `LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`, `DASHBOARD_PASSWORD` y `LITELLM_UI_PASSWORD` (la contraseña de la UI del proxy). Inicia sesión en el panel con el usuario y la contraseña definidos en `.env`.
3. Comprueba la red compartida con `docker network inspect rtk-inference-net`. Si todavía no existe, créala una vez con `docker network create rtk-inference-net`.
4. Valida la configuración e inicia los servicios con el [archivo Compose versionado](https://github.com/pathbit/LiteLlmRTKSync/blob/main/docker-compose.example.yml).

```bash
docker compose --env-file .env -f docker-compose.example.yml config --quiet
docker compose --env-file .env -f docker-compose.example.yml up -d
```

El primer comando debe terminar correctamente. Después del inicio, abre el panel en `http://127.0.0.1:9093`. El endpoint `/healthz` debe responder con HTTP 200 cuando LiteLLM Proxy esté listo y accesible para el sincronizador.

**Guías de herramientas para agentes.** [Español](https://github.com/pathbit/LiteLlmRTKSync/blob/main/docs/agent-tools.es.md) · [Português (Brasil)](https://github.com/pathbit/LiteLlmRTKSync/blob/main/docs/agent-tools.md) · [English](https://github.com/pathbit/LiteLlmRTKSync/blob/main/docs/agent-tools.en.md)

## Docker Compose

The synchronizer keeps its state in its data volume and never touches the proxy's Postgres: it
talks to the administrative API. Copy the `litellmrtk-sync` service of
[`docker-compose.example.yml`](https://github.com/pathbit/LiteLlmRTKSync/blob/main/docker-compose.example.yml)
next to your proxy, or run that file as it is: there the proxy is `litellmrtk-router`, with its
database `litellmrtk-db`.

Three details worth not skipping:

**`condition: service_healthy`, not `service_started`.** LiteLLM runs its Prisma migrations
during boot; a cycle that starts before that finds an API that answers but has no tables yet.
The proxy needs a `healthcheck` of its own for this condition to have anything to wait for.

**No fallback value on the secrets.** `${LITELLM_MASTER_KEY:?...}` makes the stack refuse to
start without it. A default published in an example file becomes the real secret of every
deployment that copied and pasted.

**A named network of its own, not the implicit default.** On the default network two stacks in
the same daemon resolve the same short name, and there is no way to tell which gateway the
synchronizer actually reached.

### Running the bundled test stack

The repository ships a complete stack — Postgres, a real LiteLLM proxy and the synchronizer:

```bash
cp .env.example .env    # fill POSTGRES_PASSWORD, LITELLM_MASTER_KEY, LITELLM_SALT_KEY, DASHBOARD_PASSWORD, LITELLM_UI_PASSWORD
docker compose -f docker-compose.test.yml up -d
```

Everything binds to loopback, and both the project name and the network name are its own
(`litellmrtksync-test`, `litellmrtksync-test-net`), so its names never collide with a stack you
already have running — not even with `docker-compose.example.yml`, whose services answer to the
very same hostnames. The host ports are the same in both files (`8083` and `9093`), so the two
stacks cannot be up at the same time.

The containers in this stack are named apart from the example's on purpose:
`litellmrtk-test-db`, `litellmrtk-test-router` and `litellmrtk-test-sync`. Every `docker exec`
elsewhere in this wiki names `litellmrtk-sync`, the example stack's container; against this one,
use `litellmrtk-test-sync`.

---

## Local virtual environment

Install [Python 3.10 or later](https://www.python.org/downloads/) and [Git](https://git-scm.com/downloads) for the source checkout. CI tests Python 3.10 through 3.14, and the official Docker image uses Python 3.14.

### 1. Clone

```bash
git clone https://github.com/pathbit/LiteLlmRTKSync.git
cd LiteLlmRTKSync
```

### 2. Create and activate

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e .
```

### 3. Configure

```bash
cp .env.example .env
```

`.env` is ignored by git and must stay that way. The example file carries no secret value by
design — see [Configuration](Configuration.md) for every variable.

The command line does not read `.env`: Compose does. For the commands below, export the
variables in your shell (`LITELLM_URL`, `LITELLM_MASTER_KEY`) or pass `--url`, and set `DATA_DIR`
to a writable directory — when `/app/data` cannot be created, the recovery file and the log are
written under your home directory.

### 4. Run

```bash
# Inspect once: keys, counts and limit findings
litellmrtksync --status --url http://127.0.0.1:8083

# One-shot pass
DATA_DIR=./data litellmrtksync --once

# Daemon with the dashboard
DATA_DIR=./data litellmrtksync --daemon
```

| Exit code | `--status` | `--once` |
| :--- | :--- | :--- |
| `0` | Limits are coherent | Keys, teams and models were read |
| `1` | A limit is incoherent, or is zero | A read failed, or the cycle was interrupted |
| `2` | Operational or configuration error | Invalid configuration |

`litellmrtksync`, `litellm-rtksync`, `LiteLlmRTKSync` and `LiteLLMRTKSync` are installed as entry
points; they are the same command.

---

## First access to the panel

There is **no factory password**. On first boot, if `DASHBOARD_PASSWORD` is empty, a recovery
credential is generated and written with mode `0600` inside the data directory. The log names
the file, never the value. Sign in with it, then set your own password on the screen.

See [Authentication](Authentication.md) for the whole flow, including headless mode.

---

## Verifying it works

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9093/healthz   # 200 = OK
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9093/          # 401 unauthenticated
```

`/healthz` is intentionally unauthenticated — it is the container's health probe — and answers
`OK` or `LITELLM_UNREACHABLE`. No route serves proxy data without a session or Basic Auth.

## Configuration: `.env` from the example

Everything is configured by environment variable, read from a `.env` next to the
compose file — Compose finds it on its own, with no flag.

```bash
make setup      # creates .env from .env.example, never overwriting an existing one
```

The target then lists the blank variables; only `POSTGRES_PASSWORD`, `LITELLM_MASTER_KEY`,
`LITELLM_SALT_KEY`, `LITELLM_UI_PASSWORD`, `INITIAL_PASSWORD` and `JWT_SECRET` must have a value.

`.env` is never versioned, and `.env.example` carries no secret value — a value
published in an example file is a public credential by definition.

## Ports

The three synchronizers listen on the **same port inside the container**
(`9090`) and publish on different host ports, so all three can run side by side.
Same for the gateways.

| Service | Inside | Published |
| :--- | :--- | :--- |
| 9Router | `20128` | `8081` |
| OmniRoute | `20128` | `8082` |
| LiteLLM | `4000` | `8083` |
| 9RTKSync panel | `9090` | `9091` |
| OmniRTKSync panel | `9090` | `9092` |
| LiteLlmRTKSync panel | `9090` | `9093` |

The article stack (`claudegravity`) keeps **`20128`**, 9Router's default port.
The repository stacks stay out of that range on purpose, so you can run the
article and all three synchronizers at once without a conflict.

All bound to `127.0.0.1`: the gateway holds real credentials and should not be
reachable from the local network.
