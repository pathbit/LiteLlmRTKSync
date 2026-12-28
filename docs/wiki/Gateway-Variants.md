# Gateway variants

*(Versão em português ao final.)*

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
| LiteLLM official, `litellm-gateway` binary alone | same image, command `litellm-gateway` | Not supported | Nothing: every route answers 501, liveliness included. The binary needs a `config.yaml` to start |
| `majiayu000/litellm-rs` | `ghcr.io/majiayu000/litellm-rs:0.11.1` | Not supported | Nothing: a different product with its own administrative API (`/v1/keys`, `/v1/teams`) and no master key in the LiteLLM sense |
| `LiteLLM-Labs/litellm-rust` | built from source, commit `76f8325` of 2026-06-25 (no published image) | Not supported | Nothing: it has none of the LiteLLM administrative routes (`/key/list`, `/team/list`, `/model/info`, `/router/settings`) |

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
[ERRO] LiteLLM: /key/list: o endereço em LITELLM_URL responde (HTTP 404), mas não expõe a API
administrativa do LiteLLM. Em implantação dividida em gateway e backend, aponte LITELLM_URL para o
backend (porta 4001). Gateways escritos só em Rust (litellm-gateway rodando sozinho, litellm-rs,
litellm-rust) não têm essa API e não são suportados.
```

Two gateways print something else:

- `litellm-rs` with its authentication on refuses the master key before it looks for the route:
  `/key/list: master key recusada` and, after a few refused requests,
  `HTTP Error 429: Too Many Requests`. The message above is what it gives with authentication off.
- `litellm-rust` answers 200 with its web page on paths it does not have: `/key/list: resposta não
  é JSON (...)`, followed by the warning that `LITELLM_URL` is probably wrong. Any web server put in
  `LITELLM_URL` gives the same.

In every case:

- `--status` prints it and exits `2`. `litellm-gateway` alone gives `HTTP 501` instead of `HTTP 404`.
- `--once` exits `1` with `[FALHA] Não foi possível ler chaves:` followed by the error.
- `/healthz` answers `503 LITELLM_UNREACHABLE`, and the gateway card on the panel says OFFLINE.
- Version 1.0.4 reported an unsupported gateway in `--status` as `Proxy LiteLLM inacessível`, although it had answered.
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
docker logs litellmrtk-sync 2>&1 | grep -F '[FALHA]' | tail -3

# Ask the address yourself: 200 application/json = administrative API; 200 text/html, 404 or 501 = not served
# there; 401 = master key refused.
# Run it where both variables are set and the address resolves (the synchronizer's image has no curl;
# from the host of the example stack the proxy is http://127.0.0.1:8083)
curl -s -o /dev/null -w '%{http_code} %{content_type}\n' -H "Authorization: Bearer $LITELLM_MASTER_KEY" "$LITELLM_URL/key/list"
```

## How this was tested

Live on 2026-12-25, in Docker, with fake data and no route out, using LiteLlmRTKSync 1.0.4 plus
the changes this page describes, against the versions in the table. Not measured: the
componentized layout deployed by the real Helm chart on Kubernetes (it was assembled from two
containers of the same image), and the componentized layout without the Rust gateway in front.
The `litellm-gateway`, `litellm-rs` and `litellm-rust` notes come from a second run on 2026-12-28
with 1.1.0.

---

# Em português

O LiteLlmRTKSync lê a API HTTP administrativa do proxy LiteLLM (`/key/list`, `/team/list`,
`/model/info`, `/router/settings`, `/health`, `/health/liveliness`) e nunca escreve no gateway.
Por isso só duas coisas mudam entre as variantes: qual endereço serve essa API, e se o produto
a tem.

## Compatibilidade

| Gateway / implantação | Testado | Resultado | O que configurar |
| :--- | :--- | :--- | :--- |
| LiteLLM oficial, proxy Python (padrão da imagem) | `ghcr.io/berriai/litellm:main-stable`, v1.115.0 | Funciona | O endereço do proxy, porta `4000` |
| LiteLLM oficial, gateway Rust na frente (`LITELLM_RUST_FIRST=true` no proxy) | mesma imagem | Funciona | O mesmo do proxy Python: o processo Rust escuta em `4000` e repassa as rotas administrativas ao Python |
| LiteLLM oficial, componentizado: um contêiner `gateway` e um contêiner `backend` (o desenho do chart Helm) | mesma imagem, comandos `gateway` e `backend` | Funciona só contra o backend | O endereço do backend, porta `4001` |
| LiteLLM oficial, binário `litellm-gateway` sozinho | mesma imagem, comando `litellm-gateway` | Não suportado | Nada: toda rota responde 501, liveliness inclusive. O binário precisa de um `config.yaml` para subir |
| `majiayu000/litellm-rs` | `ghcr.io/majiayu000/litellm-rs:0.11.1` | Não suportado | Nada: é outro produto, com API administrativa própria (`/v1/keys`, `/v1/teams`) e sem master key no sentido do LiteLLM |
| `LiteLLM-Labs/litellm-rust` | compilado do fonte, commit `76f8325` de 25/06/2026 (sem imagem publicada) | Não suportado | Nada: não tem nenhuma das rotas administrativas do LiteLLM (`/key/list`, `/team/list`, `/model/info`, `/router/settings`) |

## O que definir

Proxy Python, com ou sem o gateway Rust na frente:

```bash
LITELLM_URL=http://<proxy>:4000
LITELLM_MASTER_KEY=<a master key do proxy>
```

Implantação componentizada — o backend, não o componente gateway:

```bash
LITELLM_URL=http://<backend>:4001
LITELLM_MASTER_KEY=<a master key do proxy>
```

No componente gateway (porta `4000`), `/key/list`, `/team/list`, `/model/info` e
`/router/settings` respondem 404, enquanto `/health/liveliness` responde 200.

## Gateways não suportados

O endereço responde HTTP, mas a API administrativa não está lá. Uma implantação componentizada
apontada para o componente gateway aparece do mesmo jeito. O sincronizador imprime isto (uma
linha só, quebrada aqui):

```text
[ERRO] LiteLLM: /key/list: o endereço em LITELLM_URL responde (HTTP 404), mas não expõe a API
administrativa do LiteLLM. Em implantação dividida em gateway e backend, aponte LITELLM_URL para o
backend (porta 4001). Gateways escritos só em Rust (litellm-gateway rodando sozinho, litellm-rs,
litellm-rust) não têm essa API e não são suportados.
```

Dois gateways imprimem outra coisa:

- O `litellm-rs` com a autenticação ligada recusa a master key antes de procurar a rota:
  `/key/list: master key recusada` e, depois de alguns pedidos recusados,
  `HTTP Error 429: Too Many Requests`. A mensagem acima é a que ele dá com a autenticação desligada.
- O `litellm-rust` responde 200 com a própria página web nos caminhos que não tem:
  `/key/list: resposta não é JSON (...)`, seguido do aviso de que o `LITELLM_URL` provavelmente
  está errado. Um servidor web qualquer em `LITELLM_URL` dá o mesmo.

Em todos os casos:

- `--status` imprime a mensagem e sai com `2`. O `litellm-gateway` sozinho dá `HTTP 501` no lugar de `HTTP 404`.
- `--once` sai com `1` e `[FALHA] Não foi possível ler chaves:` seguido do erro.
- `/healthz` responde `503 LITELLM_UNREACHABLE`, e o cartão do gateway no painel diz OFFLINE.
- A versão 1.0.4 relatava um gateway não suportado, no `--status`, como `Proxy LiteLLM inacessível`, embora ele tivesse respondido.
- Um servidor que responde 200 com corpo vazio ou com um JSON qualquer é recusado do mesmo jeito:
  `... responde (HTTP 200), mas com uma resposta sem o formato da API administrativa do LiteLLM.
  Confira se LITELLM_URL aponta para o proxy LiteLLM.`

## Conferir uma implantação

```bash
# Saída 0: leu; 1: há limite incoerente ou zero; 2: a causa vem impressa
docker exec litellmrtk-sync litellmrtksync --status; echo "exit=$?"

# 200 OK, ou 503 LITELLM_UNREACHABLE
curl -s -w ' %{http_code}\n' http://127.0.0.1:9093/healthz

# A causa por trás de um 503
docker logs litellmrtk-sync 2>&1 | grep -F '[FALHA]' | tail -3

# Pergunte ao endereço: 200 application/json = API administrativa; 200 text/html, 404 ou 501 = não é
# servida ali; 401 = master key recusada.
# Rode onde as duas variáveis estão definidas e o endereço resolve (a imagem do sincronizador não tem curl;
# do host da stack de exemplo o proxy é http://127.0.0.1:8083)
curl -s -o /dev/null -w '%{http_code} %{content_type}\n' -H "Authorization: Bearer $LITELLM_MASTER_KEY" "$LITELLM_URL/key/list"
```

## Como isto foi testado

Ao vivo em 25/12/2026, em Docker, com dados falsos e sem rota de saída, usando o LiteLlmRTKSync
1.0.4 mais as mudanças que esta página descreve, contra as versões da tabela. Não medido: o
desenho componentizado implantado pelo chart Helm real em Kubernetes (ele foi montado com dois
contêineres da mesma imagem), e o desenho componentizado sem o gateway Rust na frente. As notas
sobre `litellm-gateway`, `litellm-rs` e `litellm-rust` vêm de uma segunda rodada em 28/12/2026
com a 1.1.0.
