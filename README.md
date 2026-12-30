# LiteLlmRTKSync · LiteLLM Universal Token & Connection Synchronizer

English | [Português (Brasil)](README.pt-BR.md) | [Español](README.es.md)

[![CI](https://github.com/pathbit/LiteLlmRTKSync/actions/workflows/ci.yml/badge.svg)](https://github.com/pathbit/LiteLlmRTKSync/actions/workflows/ci.yml)
[![Release and Docker Package](https://github.com/pathbit/LiteLlmRTKSync/actions/workflows/release.yml/badge.svg)](https://github.com/pathbit/LiteLlmRTKSync/actions/workflows/release.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python Version](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![Docker Package](https://img.shields.io/badge/docker-ghcr.io%2Fpathbit%2Flitellmrtksync-blue)](https://github.com/pathbit/LiteLlmRTKSync/pkgs/container/litellmrtksync)

**LiteLlmRTKSync** checks a [LiteLLM](https://github.com/BerriAI/litellm) proxy and reports virtual
keys about to expire, provider keys the provider has revoked, and rate limits that contradict each
other. It is **read-only**: LiteLLM keeps its state in Postgres and has no OAuth to renew, so
changing a limit, a key or a model stays in LiteLLM's own screens.

Sibling projects: [9RTKSync](https://github.com/pathbit/9RTKSync) for 9Router and
[OmniRTKSync](https://github.com/pathbit/OmniRTKSync) for OmniRoute.

## Features

- **Key expiry.** Expired keys and keys inside `REFRESH_MARGIN` are listed apart. A key with no
  expiry is shown as *undeclared*, not as unlimited.
- **Provider credentials.** The proxy is asked whether each model's key is still accepted. Each
  check is a real provider call; `CREDENTIAL_CHECK_ENABLED=0` turns it off.
- **Limit coherence.** For `tpm_limit`, `rpm_limit`, `max_parallel_requests` and `max_budget`:
  key ≤ team ≤ platform. LiteLLM accepts a key above its team's limit without complaint
  ([BerriAI/litellm#40866](https://github.com/BerriAI/litellm/issues/40866)). See
  [Rate Limit Coherence](docs/wiki/Rate-Limit-Coherence.md).
- **Admin API only.** No database access and no writes.
- **Dashboard.** Rendered on the server, on port `9090` in the container, published on
  `127.0.0.1:9093`.

## Quick start

You need [Docker with Compose](https://docs.docker.com/compose/install/) and [Git](https://git-scm.com/downloads).

```bash
git clone https://github.com/pathbit/LiteLlmRTKSync.git
cd LiteLlmRTKSync
cp .env.example .env    # fill in the variables below
docker network create rtk-inference-net    # once; skip if it exists
docker compose --env-file .env -f docker-compose.example.yml up -d
```

Required in `.env`: `POSTGRES_PASSWORD`, `INITIAL_PASSWORD`, `JWT_SECRET`, `LITELLM_MASTER_KEY`,
`LITELLM_SALT_KEY`, `DASHBOARD_PASSWORD` and `LITELLM_UI_PASSWORD`.

Open `http://127.0.0.1:9093`. `/healthz` answers 200 when the LiteLLM proxy is ready and reachable.

Which LiteLLM deployments and Rust gateways work: [Gateway Variants](docs/wiki/Gateway-Variants.md).

## Signing in

User `admin` (or `DASHBOARD_USER`), password `DASHBOARD_PASSWORD` from `.env`. There is no factory
password: with it empty, read the recovery credential and set a password on the screen
([Authentication](docs/wiki/Authentication.md)):

```bash
docker exec litellmrtk-sync cat /app/data/.dashboard_recovery
```

## Images

```bash
docker pull ghcr.io/pathbit/litellmrtksync:1.2.2
docker pull ghcr.io/pathbit/litellmrtksync:latest
```

A numeric tag pins a release; `:latest` follows the newest stable one. The
[latest GitHub Release](https://github.com/pathbit/LiteLlmRTKSync/releases/latest) lists the version and the
digest. [`docker-compose.example.yml`](docker-compose.example.yml) is the stack to copy. To add the
synchronizer to a gateway you already run, copy its `litellmrtk-sync` service: it needs `LITELLM_URL` and `LITELLM_MASTER_KEY`.

## Documentation

Start at the [wiki home](docs/wiki/Home.md): installation, every environment variable, the
dashboard, sign-in, logging and troubleshooting. Upgrading from 1.1.0: `pull` the new image before
`up -d --remove-orphans`, and read
[Upgrading to 1.2.0](docs/wiki/Docker-Deployment.md#upgrading-to-120).

## Development

Requires Python 3.10 or later. CI automatically tests the two latest stable Python minor releases still under support.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
make test
```

For a local run, export `LITELLM_URL` and `LITELLM_MASTER_KEY` (the command line does not read `.env`; Compose does) and set `DATA_DIR` to a writable folder. Then:

```bash
litellmrtksync --status --url http://127.0.0.1:8083
DATA_DIR=./data litellmrtksync --once
DATA_DIR=./data litellmrtksync --daemon
```

`--status` exits `0` when limits are coherent, `1` when a limit is incoherent or zero and `2` on an
operational or configuration error.

`docker-compose.test.yml` is a live stack (LiteLLM, Postgres and the synchronizer). To check a built image: `pip install ".[test]"`, `docker build -t litellmrtksync:test .`, then
`TEST_DOCKER_IMAGE=litellmrtksync:test python3 -m unittest tests/test_container.py`.

Agent tooling: [AgentDevKit resources](.pbai4devs/README.md),
[project selection](.pbai4devs/project.json), [guide](docs/agent-tools.md).

## Contributing

- `main` is the only branch and it is protected: open a pull request from a fork and wait for CI.
- Commits carry the human contributor's identity. Coding agents never sign commits or add agent
  attribution.
- Report bugs and ask for providers in [GitHub Issues](https://github.com/pathbit/LiteLlmRTKSync/issues).
- Upstream gateway: [LiteLLM on GitHub](https://github.com/BerriAI/litellm).

## License

MIT. See [LICENSE](https://github.com/pathbit/LiteLlmRTKSync/blob/main/LICENSE).

Developed with ❤️ by [Pathbit](https://www.pathbit.com.br/)
