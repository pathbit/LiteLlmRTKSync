# LiteLlmRTKSync · LiteLLM Universal Token & Connection Synchronizer

[![CI](https://github.com/pathbit/LiteLlmRTKSync/actions/workflows/ci.yml/badge.svg)](https://github.com/pathbit/LiteLlmRTKSync/actions/workflows/ci.yml)
[![Release and Docker Package](https://github.com/pathbit/LiteLlmRTKSync/actions/workflows/release.yml/badge.svg)](https://github.com/pathbit/LiteLlmRTKSync/actions/workflows/release.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python Version](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Docker Package](https://img.shields.io/badge/docker-ghcr.io%2Fpathbit%2Flitellmrtksync-blue)](https://github.com/pathbit/LiteLlmRTKSync/pkgs/container/litellmrtksync)

**`LiteLlmRTKSync`** (*LiteLLM Universal Token & Connection Synchronizer*) is the
read-only health guardian for [LiteLLM](https://github.com/BerriAI/litellm)
proxies. It reports virtual keys about to expire, provider keys the catalogue
still trusts but the provider has revoked, and rate-limit ceilings that
contradict each other — three states nobody is told about until a request fails.

Third of the RTKSync family, after [9RTKSync](https://github.com/pathbit/9RTKSync)
(9Router) and [OmniRTKSync](https://github.com/pathbit/OmniRTKSync) (OmniRoute).

## Início rápido

[English](docs/wiki/Installation.md#quick-start) · [Español](docs/wiki/Installation.md#inicio-rápido)

### Pré-requisitos

Instale [Docker com Compose](https://docs.docker.com/compose/install/) e [Git](https://git-scm.com/downloads) para clonar o repositório. Para desenvolver fora do contêiner, instale [Python 3.10 ou posterior](https://www.python.org/downloads/) e use um ambiente virtual.

### Executar e conferir

1. Clone o repositório com `git clone https://github.com/pathbit/LiteLlmRTKSync.git`.
2. Na raiz do repositório, copie [`.env.example`](.env.example) para `.env` e preencha `POSTGRES_PASSWORD`, `INITIAL_PASSWORD`, `JWT_SECRET`, `LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`, `DASHBOARD_PASSWORD` e `LITELLM_UI_PASSWORD` (a senha da UI do proxy). Entre no painel com o usuário e a senha definidos no `.env`.
3. Confira a rede compartilhada com `docker network inspect rtk-inference-net`. Se ela ainda não existir, crie-a uma vez com `docker network create rtk-inference-net`.
4. Valide a configuração e suba os serviços com o [Compose versionado](docker-compose.example.yml).

```bash
docker compose --env-file .env -f docker-compose.example.yml config --quiet
docker compose --env-file .env -f docker-compose.example.yml up -d
```

O primeiro comando deve terminar sem erros. Após a inicialização, abra o painel em `http://127.0.0.1:9093`. O endpoint `/healthz` deve responder com HTTP 200 quando o LiteLLM Proxy estiver pronto e acessível ao sincronizador.

**Guias dos kits de agentes.** [Português (Brasil)](docs/agent-tools.md) · [English](docs/agent-tools.en.md) · [Español](docs/agent-tools.es.md)

Os detalhes técnicos deste README seguem em inglês.

## Documentation

The [project documentation](docs/wiki/Home.md) covers installation, the complete
environment-variable contract, the dashboard, authentication and break-glass recovery,
persistent logging, architecture, troubleshooting, rate-limit coherence, and how to size a
team against an API tier. [Gateway Variants](docs/wiki/Gateway-Variants.md) says which LiteLLM
deployments and Rust gateways work, and what to set for each.

Edit the files in `docs/wiki/` and open a pull request to update the documentation.

---

## Why this is not a copy of its siblings

9RTKSync and OmniRTKSync **renew** OAuth credentials: their gateway stores
tokens that expire, and nobody notices when one dies until a request fails.

LiteLLM has no consumer OAuth. Its credentials are provider API keys in the
model catalogue and virtual keys the proxy issues itself, and its state lives in
Postgres behind Prisma — there is no SQLite file to read. **So there is nothing
to renew here**, and everything this tool does is **read-only**: it reports and
validates. Changing a limit, a key or a model is the operator's call, through
LiteLLM's own screens.

---

## Core Features

* **Virtual Key Expiry Watch**
  * `LiteLLM_VerificationToken.expires` passes in silence, and the first sign is
    a request failing. Keys already expired and keys inside the renewal margin
    are reported separately.
  * An undeclared expiry is reported as *undeclared*, never as "unlimited".
* **Live Provider Credential Validation**
  * A provider key registered in the model catalogue may already have been
    revoked; the proxy only finds out when it tries to use it. Each key is
    checked against its own provider instead of being assumed healthy.
* **Rate-Limit Coherence Enforcement**
  * One rule, applied field by field across `tpm_limit`, `rpm_limit`,
    `max_parallel_requests` and `max_budget`: **key ≤ team ≤ platform default**.
  * Verified against a real proxy: a team capped at `rpm_limit=60` accepts a key
    declaring `rpm_limit=600` without complaint. The effective limit is always
    the most restrictive on the path, so the larger number exists only in the
    record — whoever configured it believes they have 600 and gets 60.
  * Upstream report: [BerriAI/litellm#40866](https://github.com/BerriAI/litellm/issues/40866).
* **Administrative API Only, Never the Database**
  * The Prisma schema changes between releases, and writing to the table would
    skip the invariants the proxy enforces.
* **Built-in Web Dashboard**
  * Lightweight server on port `9090` (published on `9093` by the compose files),
    rendered entirely server-side.

---

## 🔑 Signing in to the dashboard

| | |
| :--- | :--- |
| **Address** | `http://localhost:9093` |
| **User** | `admin` — or whatever you set in `DASHBOARD_USER` |
| **Password** | the value of `DASHBOARD_PASSWORD` in your `.env` |

There is **no factory password**. With `DASHBOARD_PASSWORD` empty, sign in as `admin` with the
recovery credential generated on first boot, then set a password on the screen
([Authentication](docs/wiki/Authentication.md)):

```bash
docker exec litellmrtk-sync cat /app/data/.dashboard_recovery
```

The proxy's own UI has another password, `LITELLM_UI_PASSWORD`.

> **Português:** o painel pede usuário e senha. O usuário é `admin` (ou o que
> estiver em `DASHBOARD_USER`) e a senha é a que **você** definir em
> `DASHBOARD_PASSWORD` no `.env` — não existe senha de fábrica, porque um valor
> fixo publicado na imagem é uma credencial pública. Se subiu sem definir senha,
> use o comando acima para ler a credencial de recuperação e entre com ela.

## Running with Docker

`make setup` creates `.env` from [`.env.example`](.env.example);
[Installation](docs/wiki/Installation.md) lists the ports.

GitHub Actions publishes the official GHCR images from a version tag whose commit is on `main` and whose number matches `pyproject.toml`. The workflow tests the package, checks the installed CLI and version on both architectures, and checks the dashboard in the release container. It promotes the verified digest to `:latest` after publishing the newest stable GitHub Release. Use a numeric tag to pin a release or `:latest` to follow the newest stable release. The [latest GitHub Release](https://github.com/pathbit/LiteLlmRTKSync/releases/latest) lists the current version and image digest. See the [Docker Deployment Guide](docs/wiki/Docker-Deployment.md) for commands.

```bash
docker pull ghcr.io/pathbit/litellmrtksync:1.1.0
docker pull ghcr.io/pathbit/litellmrtksync:latest
```

[`docker-compose.example.yml`](docker-compose.example.yml) is the stack to copy. To add the
synchronizer to a gateway you already run, copy its `litellmrtk-sync` service:
it needs `LITELLM_URL` and `LITELLM_MASTER_KEY`.

---

## Local Development in Virtual Environment

Use a virtual environment for local runs. The package requires Python 3.10 or later. CI tests Python 3.10 through 3.14, and the Docker image uses Python 3.14.

### 1. Clone the Repository

```bash
git clone https://github.com/pathbit/LiteLlmRTKSync.git
cd LiteLlmRTKSync
```

### 2. Create and Activate the Virtual Environment

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e .
```

### 3. Configure Environment Variables (.env)

Copy the official template to create your local `.env` file (the `.env` file is strictly ignored by git):

```bash
cp .env.example .env
```

The command line does not read `.env`: Compose does. For the commands below, export the variables in your shell (`LITELLM_URL`, `LITELLM_MASTER_KEY`) or pass `--url`, and set `DATA_DIR` to a writable directory — when `/app/data` cannot be created, the recovery file and the log are written under your home directory.

### 4. Available CLI Commands

```bash
# Inspect the proxy once: keys, counts and limit findings
litellmrtksync --status --url http://127.0.0.1:8083

# Run an immediate one-shot inspection pass
DATA_DIR=./data litellmrtksync --once

# Run continuous background daemon with web dashboard on port 9090
DATA_DIR=./data litellmrtksync --daemon
```

`--status` returns `0` when limits are consistent, `1` when a limit is incoherent or zero, and `2` on an operational or configuration error, so it drops straight into CI. It keeps dashboard recovery and logs untouched.

`--once` returns `0` only when keys, teams and models were read, `1` when a read fails or the cycle is interrupted, and `2` when the configuration is invalid.

---

## Environment Variables

[Configuration](docs/wiki/Configuration.md) lists every variable; [`.env.example`](.env.example) is
the template.

---

## Web Dashboard

When running with `ENABLE_WEB_DASHBOARD=1`, access the dashboard in your browser:

👉 **http://localhost:9093**

Dashboard capabilities:
* Four counters: virtual keys, teams, keys expiring soon or expired, limit findings.
* Expiry countdown per virtual key, with an undeclared expiry shown as undeclared.
* Limit findings counter; the text of each finding is in the scheduler's per-cycle log and in `--status`.
* Proxy liveness card against `/health/liveliness`, with the measured latency and the proxy base URL; the panel's own `/healthz` answers `OK` or `LITELLM_UNREACHABLE`.
* English, Portuguese and Spanish in the flag selector, stored server-side so the choice survives a browser change.
* Background scheduler (`CRON_ENABLED`/`CRON_INTERVAL`) with a per-cycle log of what it found, readable from the panel itself.
* One cycle trigger and one only (`POST /acoes/cron`), which is also what the header's primary button submits, page reload (`POST /acoes/atualizar`), on-demand proxy probe (`POST /acoes/testar-gateway`) and state as JSON (`GET /api/status` for the counters, which are `null` rather than `0` when the last cycle could not read them, and `GET /api/cron-status` for the scheduler).
* One `(i)` button per table row, opening a modal with the full detail — virtual key limits, budget ceiling and expiry instant; a model's API base and where its credential comes from. Never the key itself.

---

## Unit and Integration Testing

You can run the test suite with zero installations on your host machine (Docker only), or locally via your virtual environment.

### Option 1. Bring up the test stack (LiteLLM + Postgres + synchronizer)

The only requirement is Docker. This starts the stack; the suite itself runs with option 2. Fill `POSTGRES_PASSWORD`, `LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`, `DASHBOARD_PASSWORD` and `LITELLM_UI_PASSWORD` in `.env` first:

```bash
# A real LiteLLM + Postgres stack
docker compose -f docker-compose.test.yml up -d
```

### Option 2. Local Virtual Environment (Optional Prerequisites)

To run the tests directly on your host, use a supported Python version in a virtual environment.

```bash
source .venv/bin/activate
make test
# Or directly
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py"
```

### Option 3. Automated Docker Image Validation with Testcontainers

Validates that the generated Docker image boots cleanly, exposes the web dashboard on port 9090, responds on `/login` (200 OK) and `/healthz`, and executes CLI commands:

```bash
# Install package with test dependencies
pip install ".[test]"

docker build -t litellmrtksync:test .

# Run Testcontainers against the image you built
TEST_DOCKER_IMAGE=litellmrtksync:test python3 -m unittest tests/test_container.py -v
```

A passing run reports `OK`. The smoke test requires a running Docker daemon and the named image. It checks the installed CLI and expects HTTP 200 from `/login`. With the LiteLLM Proxy unavailable, the isolated container returns HTTP 503 with `LITELLM_UNREACHABLE`.

---

## Security posture

Inherited from the siblings, for the same reasons:

- the page is rendered entirely on the server — no endpoint serves proxy state
  to an unauthenticated browser;
- security headers, including a Content-Security-Policy, on **every** response,
  the `401` included;
- no credential ever reaches a response body, a log line or a banner: a key with
  no alias is shown masked, and a model reports *whether* it has a key, never
  which;
- a cross-origin `POST` is refused;
- there is no factory password: a static default is a public credential by
  definition.

---

# Em português

Terceiro da família RTKSync. **Não é cópia dos irmãos:** o LiteLLM não tem OAuth
de consumidor, e o estado dele vive em Postgres via Prisma, não num SQLite em
disco. Aqui não há o que renovar — há o que verificar, e três coisas que ninguém
verifica sozinho:

1. uma **chave virtual vence em silêncio**, e o primeiro sinal é a requisição
   falhando;
2. uma **chave de provedor cadastrada num modelo pode ter sido revogada**, e o
   proxy só descobre na hora de usar;
3. um **limite de chave acima do limite do time é aceito sem reclamação** —
   verificado contra um proxy real: um time com `rpm_limit=60` aceita uma chave
   declarando `rpm_limit=600`. Vale sempre o teto mais restritivo do caminho,
   então o número maior existe só no cadastro, e quem configurou acredita ter
   600 e recebe 60.

Tudo aqui é **somente leitura**. A ferramenta relata e valida; alterar limite,
chave ou modelo é decisão do operador, pelas telas do próprio LiteLLM.

**Coerência de limites:** uma regra só, campo a campo em `tpm_limit`,
`rpm_limit`, `max_parallel_requests` e `max_budget` — nenhum nível pode declarar
valor maior que o de cima: **chave ≤ time ≤ padrão da plataforma**. O teto da
plataforma vem de `PLATFORM_RPM_LIMIT`, `PLATFORM_TPM_LIMIT` e
`PLATFORM_MAX_BUDGET`; deixá-los vazios é uma escolha, não um erro. O gateway não aplica
esse teto: ele é a política deste sincronizador, e o valor declarado continua valendo.

[**Documentação completa**](docs/wiki/) com instalação, contrato de variáveis, painel,
autenticação e recuperação, log persistente, arquitetura, diagnóstico, coerência
de limites e como dimensionar um time contra um tier de API.
[Variantes de gateway](docs/wiki/Gateway-Variants.md#em-português) diz quais implantações do
LiteLLM e quais gateways em Rust funcionam, e o que configurar em cada uma.

Veja o [início rápido em português](#início-rápido) para configurar a stack e abrir o painel.

---

## AgentDevKit and AgentModelKit

The repository tracks the [shared AgentDevKit resources](.pbai4devs/README.md)
and the [project’s agent selection](.pbai4devs/project.json). Use the quick start
to restore the local Codex references and configure models for OpenCode.

[Português do Brasil](docs/agent-tools.md) · [English](docs/agent-tools.en.md) · [Español](docs/agent-tools.es.md)

---

## Contributing and Branch Protection

* This repository keeps only the protected `main` branch. Open pull requests from a fork and wait for the required CI checks.
* Commits use the human contributor's identity. Coding agents never sign commits or add agent attribution. If a cryptographic signature is required, the human contributor signs.
* For bug reports or new provider requests, please open an issue in [GitHub Issues](https://github.com/pathbit/LiteLlmRTKSync/issues).
* Official upstream proxy: [LiteLLM on GitHub](https://github.com/BerriAI/litellm).

---

## 📄 License

Distributed under the MIT License. The full text is available in [LICENSE](https://github.com/pathbit/LiteLlmRTKSync/blob/main/LICENSE).

In practice: use, copy, modify, and distribute freely, including commercially, provided that copyright and license notices accompany copies. The software is provided as is, without warranty.

---

Developed with ❤️ by [Pathbit](https://www.pathbit.com.br/)
