# Gateway variants

English | [Português (Brasil)](Gateway-Variants-pt-BR.md)

LiteLlmRTKSync reads the administrative HTTP API of the LiteLLM proxy (`/key/list`, `/team/list`,
`/model/info`, `/router/settings`, `/health`, `/health/liveliness`) and never writes to the
gateway. So only two things change between variants: which address serves that API, and whether
the product has it at all.

## Compatibility

| Gateway / deployment | Tested | Result | What to configure |
| :--- | :--- | :--- | :--- |
| LiteLLM official, Python proxy (the image default) | `ghcr.io/berriai/litellm:main-stable`, v1.115.0 | Works | The proxy's address, port `4000` |
| LiteLLM official, Rust gateway in front (`LITELLM_RUST_FIRST=true` on the proxy) | same image | Works | Same as the Python proxy: the Rust process listens on `4000` and forwards the administrative routes to Python |
| LiteLLM official, componentized: one `gateway` container and one `backend` container (the Helm chart layout) | same image, commands `gateway` and `backend` | Works against the backend only | The backend's address, port `4001` |
| LiteLLM official, `litellm-gateway` binary alone | same image, command `litellm-gateway` | Not supported | Nothing: every route answers 501, liveliness included |
| `majiayu000/litellm-rs` | `ghcr.io/majiayu000/litellm-rs:0.11.1` | Not supported | Nothing: a different product with its own administrative API (`/v1/keys`, `/v1/teams`) and no master key in the LiteLLM sense |
| `LiteLLM-Labs/litellm-rust` | built from source, commit `76f8325` of 2026-06-25 (no published image) | Not supported | Nothing: it serves `/health` and `/v1/models` only; virtual keys, teams, limits and budgets do not exist in it |

## What to set

Python proxy, with or without the Rust gateway in front:

```bash
LITELLM_URL=http://<proxy>:4000
LITELLM_MASTER_KEY=<the proxy's master key>
```

Componentized deployment — the backend, not the gateway component:

```bash
LITELLM_URL=http://<backend>:4001
LITELLM_MASTER_KEY=<the proxy's master key>
```

On the gateway component (port `4000`) `/key/list`, `/team/list`, `/model/info` and
`/router/settings` answer 404 while `/health/liveliness` answers 200.

## Gateways that are not supported

The address answers HTTP, but the administrative API is not there. A componentized deployment
pointed at its gateway component looks the same. The synchronizer prints this, in Portuguese
(one line, wrapped here):

```text
[ERROR] LiteLLM: /key/list: o endereço em LITELLM_URL responde (HTTP 404), mas não expõe a API
administrativa do LiteLLM. Em implantação dividida em gateway e backend, aponte LITELLM_URL para o
backend (porta 4001). Gateways escritos só em Rust (litellm-gateway rodando sozinho, litellm-rs,
litellm-rust) não têm essa API e não são suportados.
```

- `--status` prints it and exits `2`. `litellm-gateway` alone gives `HTTP 501` instead of `HTTP 404`.
- `--once` exits `1` with `[FAILURE] Não foi possível ler chaves:` followed by the same text.
- `/healthz` answers `503 LITELLM_UNREACHABLE`, and the gateway card on the dashboard says OFFLINE.
- A server that answers 200 with an empty body or unrelated JSON is refused the same way:
  `... responde (HTTP 200), mas com uma resposta sem o formato da API administrativa do LiteLLM.
  Confira se LITELLM_URL aponta para o proxy LiteLLM.`

## Check a deployment

```bash
# Exit 0: read; 1: a limit is incoherent or zero; 2: the cause is printed
docker exec litellmrtk-sync litellmrtksync --status; echo "exit=$?"

# 200 OK, or 503 LITELLM_UNREACHABLE
curl -s -w ' %{http_code}\n' http://127.0.0.1:9093/healthz

# The cause behind a 503
docker logs litellmrtk-sync 2>&1 | grep -F '[ERROR]' | tail -3

# Ask the address yourself: 200 = administrative API, 404 or 501 = not served there, 401 = master key refused.
# Run it where both variables are set and the address resolves (the synchronizer's image has no curl;
# from the host of the example stack the proxy is http://127.0.0.1:8083)
curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $LITELLM_MASTER_KEY" "$LITELLM_URL/key/list"
```

## How this was tested

Live on 2026-12-25, in Docker, with fake data and no route out, against the versions in the
table. Not measured: the
componentized layout deployed by the real Helm chart on Kubernetes (it was assembled from two
containers of the same image), and the componentized layout without the Rust gateway in front.
