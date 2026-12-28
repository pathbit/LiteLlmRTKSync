# Docker & Docker Compose Deployment Guide

*(Versão em português disponível na segunda metade desta página.)*

Complete guide to deploying **LiteLlmRTKSync** and **LiteLLM Proxy** via Docker and Docker Compose, including token optimization with **Headroom** and **Caveman**, remote access via **Cloudflare Tunnel** and **Tailscale**.

---

## 1. Official packages and image versions

Official multi-architecture Docker images (`linux/amd64` and `linux/arm64`) are published to the GitHub Container Registry (GHCR):

Use a numeric tag to pin a release or `:latest` to follow the newest stable release. A pull request to `main` runs CI. The release workflow publishes the image from the version tag. Find the current release tag in the [latest GitHub Release](https://github.com/pathbit/LiteLlmRTKSync/releases/latest). To pin Compose, use the same numeric tag in its `image` field.

```bash
docker pull ghcr.io/pathbit/litellmrtksync:1.1.0
docker pull ghcr.io/pathbit/litellmrtksync:latest
docker buildx imagetools inspect ghcr.io/pathbit/litellmrtksync:1.1.0
```

The manifest lists `linux/amd64` and `linux/arm64`. Its `Digest` should match the value in the GitHub Release notes.

For rollback, pull the previously deployed numeric tag.

---

## Upgrading to 1.1.0

What may need an action from you:

- **`LITELLM_UI_PASSWORD`** is now required in `.env`: it is the proxy UI password, which used to be `DASHBOARD_PASSWORD`.
- **Provider keys** are no longer handed to the proxy: a model that reads `os.environ/NAME` needs a `- NAME` line in the `environment` of the proxy service.
- **Pinned images**: the example compose runs `decolua/9router:0.6.5` and `headroom:0.46.0` instead of `latest`. If yours already runs a newer release, keep your tag.
- **Panel host name.** A panel reached by a name with a dot (`panel.example.com`) needs that name in `ALLOWED_HOSTS`. IP addresses, names without a dot and the single sign-on public address are still accepted.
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

## 4. Token & Cost Optimization: Headroom & Caveman

AI coding agents (such as **Claude Code**, **Cursor**, **Windsurf**, and **Roo Code**) consume vast amounts of tokens when sending large files, terminal logs, git diffs, and conversational explanations. Using **Headroom** and **Caveman** together drastically cuts token consumption and prevents rate limits.

```
┌────────────────────────────────┐
│   Coding Agent / Developer     │
│   (Claude Code / Cursor)       │
└───────────────┬────────────────┘
                │
                ▼
┌────────────────────────────────┐
│      Caveman (Plugin/Skill)    │  <-- Minimizes OUTPUT tokens
│   (Enforces concise responses) │
└───────────────┬────────────────┘
                │
                ▼
┌────────────────────────────────┐
│     Headroom (Proxy: 8787)     │  <-- Compresses INPUT tokens
│  (Trims logs, AST & context)   │
└───────────────┬────────────────┘
                │
                ▼
┌────────────────────────────────┐
│     LiteLLM (Gateway: 8083)    │  <-- Multi-Provider Model Routing
└───────────────▲────────────────┘
                │
┌───────────────┴────────────────┐
│ LiteLlmRTKSync (Guardian: 9093)│  <-- Read-only checks: expiry, credentials, limits
└────────────────────────────────┘
```

### Headroom: Input Token Compression Proxy

Headroom acts as a middleware proxy sitting between your coding agent and LiteLLM:
- Analyzes context payloads, logs, git diffs, and structured JSON.
- Compresses input tokens by 20% to 80% without losing critical code semantics.
- To start with Docker Compose:

```bash
docker compose -f docker-compose.example.yml --profile headroom up -d
```

Configure your coding tool to point to Headroom (`http://127.0.0.1:8787/v1`) with a LiteLLM **virtual key** issued for that tool. Headroom automatically proxies optimized requests to `http://litellmrtk-router:4000`.

### Caveman: Output Token Reduction Skill

While Headroom compresses what the LLM *reads*, Caveman minimizes what the LLM *writes*:
- Enforces an ultra-terse, compact agent communication style ("concise mode").
- Strips conversational filler, preamble, and pleasantries while maintaining strict accuracy for code edits and terminal actions.
- Configured in Claude Code (`settings.local.json` prompt instructions) or agent system instructions.

---

## 5. Remote Access: Cloudflare Tunnel & Tailscale

Ports are bound to `127.0.0.1`. Read [Remote Access](Remote-Access.md) before enabling either
profile: the tunnel puts the proxy's login screen, where a weak password hands over the whole
proxy, within anyone's reach.

```bash
# Public URL through Cloudflare. Without TUNNEL_TOKEN it is a quick tunnel to the proxy, and
# `docker logs litellmrtk-tunel` shows the address. With TUNNEL_TOKEN in .env it is your
# named tunnel: set its destination at Cloudflare to http://litellmrtk-router:4000.
docker compose -f docker-compose.example.yml --profile tunel up -d

# Joins your tailnet with TS_AUTHKEY from .env, and publishes nothing on it.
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

---

*(Versão em Português)*

# Guia de Implantação via Docker e Docker Compose

Guia completo para implantar o **LiteLlmRTKSync** e o **LiteLLM Proxy** via Docker e Docker Compose, com otimização de tokens via **Headroom** e **Caveman**, acesso remoto seguro via **Cloudflare Tunnel** e **Tailscale**.

## 1. Pacotes oficiais e versões de imagem

As imagens oficiais para `linux/amd64` e `linux/arm64` são publicadas no GitHub Container Registry. Use a tag numérica para fixar uma release ou `:latest` para acompanhar a versão estável mais recente. Pull requests para `main` passam pelo CI. O fluxo de release publica a imagem a partir da tag da versão. Consulte a [última release no GitHub](https://github.com/pathbit/LiteLlmRTKSync/releases/latest) para ver a tag atual. No Compose, fixe a mesma tag no campo `image`.

```bash
docker pull ghcr.io/pathbit/litellmrtksync:1.1.0
docker pull ghcr.io/pathbit/litellmrtksync:latest
docker buildx imagetools inspect ghcr.io/pathbit/litellmrtksync:1.1.0
```

O manifesto lista `linux/amd64` e `linux/arm64`. O campo `Digest` deve coincidir com o valor nas notas da release no GitHub.

Para reverter, use a tag numérica que estava em produção.

## Atualizando para a 1.1.0

O que pode pedir uma ação sua:

- **`LITELLM_UI_PASSWORD`** passa a ser obrigatória no `.env`: é a senha da interface do proxy, que antes era a `DASHBOARD_PASSWORD`.
- **Chaves de provedor** não são mais entregues ao proxy: um modelo que lê `os.environ/NOME` precisa de uma linha `- NOME` no `environment` do serviço do proxy.
- **Imagens fixadas**: o compose de exemplo usa `decolua/9router:0.6.5` e `headroom:0.46.0` em vez de `latest`. Se a sua instalação já roda uma versão mais nova, mantenha a sua tag.
- **Nome de host do painel.** Um painel acessado por um nome com ponto (`painel.exemplo.com`) precisa desse nome em `ALLOWED_HOSTS`. Endereços IP, nomes sem ponto e o endereço público do login único continuam aceitos.
- **Scripts que reaproveitam o cookie de sessão** precisam enviar `Origin` nos POSTs, e a troca de senha feita com sessão pede a senha atual. Scripts com Basic Auth não precisam de nada.
- **Login local desligado** (login único): o Basic Auth aceita somente a credencial de recuperação, não mais a senha local.
- **`/api/status`** responde `null`, e não `0`, para o que o último ciclo não conseguiu contar, e traz `lastCycleFailed`.

## 2. Implantação Rápida com Docker Run

Para executar o sincronizador apontando para um LiteLLM já existente:

```bash
docker run -d \
  --name litellmrtk-sync \
  --restart unless-stopped \
  -p 127.0.0.1:9093:9090 \
  -v litellmrtksync_data:/app/data \
  -e LITELLM_URL=http://host.docker.internal:4000 \
  -e LITELLM_MASTER_KEY=sua-master-key \
  -e DASHBOARD_USER=admin \
  -e DASHBOARD_PASSWORD=sua-senha-segura \
  ghcr.io/pathbit/litellmrtksync:latest
```

`LITELLM_URL` é o endereço que serve a API administrativa do LiteLLM: o proxy, ou o backend na
porta `4001` quando o LiteLLM está implantado em gateway e backend separados. Veja
[Variantes de gateway](Gateway-Variants.md#em-português).

## 3. Implantação Completa com Docker Compose

```bash
# 1. Prepare as variáveis de ambiente e preencha POSTGRES_PASSWORD, INITIAL_PASSWORD,
#    JWT_SECRET, LITELLM_MASTER_KEY, LITELLM_SALT_KEY, DASHBOARD_PASSWORD e LITELLM_UI_PASSWORD
cp .env.example .env

# 2. Crie a rede compartilhada (uma vez) e inicie a stack
docker network inspect rtk-inference-net >/dev/null 2>&1 || docker network create rtk-inference-net
docker compose -f docker-compose.example.yml up -d
```

Acesse o painel web em: **http://localhost:9093**

## 4. Otimização de Tokens: Headroom e Caveman

A combinação de **Headroom** e **Caveman** atua em duas frentes complementares:
1. **Headroom (Entrada/Input):** Middleware proxy que intercepta context windows, logs de compilação e comandos git diff, compactando a carga antes do envio ao LiteLLM. Ative via perfil:
   ```bash
   docker compose -f docker-compose.example.yml --profile headroom up -d
   ```
   Aponte seus clientes para `http://127.0.0.1:8787/v1`.
2. **Caveman (Saída/Output):** Instrução de estilo conciso para agentes (Claude Code / Cursor) que elimina rodeios e respostas prolixas, gerando respostas diretas e economizando 30% a 60% de tokens de saída.

## 5. Acesso Remoto: Cloudflare Tunnel e Tailscale

As portas ficam em `127.0.0.1`. Leia [Acesso remoto](Remote-Access.md#em-português) antes de
ligar qualquer um dos perfis: o túnel põe ao alcance de qualquer um a tela de login do proxy,
onde uma senha fraca entrega o proxy inteiro.

```bash
# URL pública pela Cloudflare. Sem TUNNEL_TOKEN é um quick tunnel para o proxy, e
# `docker logs litellmrtk-tunel` mostra o endereço. Com TUNNEL_TOKEN no .env é o seu túnel
# nomeado: configure o destino na Cloudflare como http://litellmrtk-router:4000.
docker compose -f docker-compose.example.yml --profile tunel up -d

# Entra na sua tailnet com o TS_AUTHKEY do .env e não publica nada nela.
docker compose -f docker-compose.example.yml --profile tailnet up -d
```

Nenhum dos dois perfis foi executado para esta página.

## 6. Healthchecks dos contêineres

```bash
docker compose -f docker-compose.example.yml ps
```

O sincronizador expõe `/healthz` na porta 9090 (9093 no host):
- `OK` (HTTP 200): sincronizador ativo e LiteLLM legível.
- `LITELLM_UNREACHABLE` (HTTP 503): o proxy não responde, ou responde e a API
  administrativa dele não pode ser lida. Veja [Troubleshooting](Troubleshooting.md).


## Imágenes oficiales y versión fija

Las imágenes de GitHub Container Registry admiten `linux/amd64` y `linux/arm64`. Usa una etiqueta numérica para fijar una versión o `:latest` para seguir la versión estable más reciente. Las solicitudes de cambio a `main` pasan por CI. El flujo de publicación toma la imagen de la etiqueta de versión. Consulta la [última versión de GitHub](https://github.com/pathbit/LiteLlmRTKSync/releases/latest) para conocer la etiqueta actual. En Compose, fija la misma etiqueta numérica en el campo `image`. Para volver a una versión previa, usa la etiqueta numérica que estaba en producción.

```bash
docker pull ghcr.io/pathbit/litellmrtksync:1.1.0
docker pull ghcr.io/pathbit/litellmrtksync:latest
docker buildx imagetools inspect ghcr.io/pathbit/litellmrtksync:1.1.0
```

El manifiesto enumera `linux/amd64` y `linux/arm64`. El campo `Digest` debe coincidir con el valor de las notas de la versión en GitHub.

## Actualizar a 1.1.0

Lo que puede requerir una acción por tu parte:

- **`LITELLM_UI_PASSWORD`** pasa a ser obligatoria en `.env`: es la contraseña de la interfaz del proxy, que antes era `DASHBOARD_PASSWORD`.
- **Las claves de proveedor** ya no se entregan al proxy: un modelo que lee `os.environ/NOMBRE` necesita una línea `- NOMBRE` en el `environment` del servicio del proxy.
- **Imágenes fijadas**: el compose de ejemplo usa `decolua/9router:0.6.5` y `headroom:0.46.0` en lugar de `latest`. Si tu instalación ya ejecuta una versión más nueva, conserva tu etiqueta.
- **Nombre de host del panel.** Un panel al que se accede por un nombre con punto (`panel.ejemplo.com`) necesita ese nombre en `ALLOWED_HOSTS`. Las direcciones IP, los nombres sin punto y la dirección pública del inicio de sesión único se siguen aceptando.
- **Los scripts que reutilizan la cookie de sesión** deben enviar `Origin` en sus POST, y el cambio de contraseña hecho con una sesión pide la contraseña actual. Los scripts con Basic Auth no necesitan nada.
- **Inicio de sesión local desactivado** (inicio de sesión único): Basic Auth solo acepta la credencial de recuperación, ya no la contraseña local.
- **`/api/status`** responde `null`, no `0`, para lo que el último ciclo no pudo contar, y añade `lastCycleFailed`.
