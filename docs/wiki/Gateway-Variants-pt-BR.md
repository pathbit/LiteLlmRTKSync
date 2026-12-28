# Variantes de gateway

[English](Gateway-Variants.md) | Português (Brasil) | [Español](Gateway-Variants-es.md)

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
[ERROR] LiteLLM: /key/list: the address in LITELLM_URL answers (HTTP 404) but does not expose the
LiteLLM management API. In a deployment split into gateway and backend, point LITELLM_URL to the
backend (port 4001). Gateways written only in Rust (litellm-gateway running alone, litellm-rs,
litellm-rust) do not have this API and are not supported.
```

Dois gateways imprimem outra coisa:

- O `litellm-rs` com a autenticação ligada recusa a master key antes de procurar a rota:
  `/key/list: master key refused` e, depois de alguns pedidos recusados,
  `HTTP Error 429: Too Many Requests`. A mensagem acima é a que ele dá com a autenticação desligada.
- O `litellm-rust` responde 200 com a própria página web nos caminhos que não tem:
  `/key/list: the answer is not JSON (...)`, seguido do aviso de que o `LITELLM_URL` provavelmente
  está errado. Um servidor web qualquer em `LITELLM_URL` dá o mesmo.

Em todos os casos:

- `--status` imprime a mensagem e sai com `2`. O `litellm-gateway` sozinho dá `HTTP 501` no lugar de `HTTP 404`.
- `--once` sai com `1` e `[FAILURE] Could not read keys:` seguido do erro.
- `/healthz` responde `503 LITELLM_UNREACHABLE`, e o cartão do gateway no painel diz OFFLINE.
- Um servidor que responde 200 com corpo vazio ou com um JSON qualquer é recusado do mesmo jeito:
  `... answers (HTTP 200), but not in the shape of the LiteLLM management API.
  Check that LITELLM_URL points to the LiteLLM proxy.`

## Conferir uma implantação

```bash
# Saída 0: leu; 1: há limite incoerente ou zero; 2: a causa vem impressa
docker exec litellmrtk-sync litellmrtksync --status; echo "exit=$?"

# 200 OK, ou 503 LITELLM_UNREACHABLE
curl -s -w ' %{http_code}\n' http://127.0.0.1:9093/healthz

# A causa por trás de um 503
docker logs litellmrtk-sync 2>&1 | grep -F '[ERROR]' | tail -3

# Pergunte ao endereço: 200 application/json = API administrativa; 200 text/html, 404 ou 501 = não é
# servida ali; 401 = master key recusada.
# Rode onde as duas variáveis estão definidas e o endereço resolve (a imagem do sincronizador não tem curl;
# do host da stack de exemplo o proxy é http://127.0.0.1:8083)
curl -s -o /dev/null -w '%{http_code} %{content_type}\n' -H "Authorization: Bearer $LITELLM_MASTER_KEY" "$LITELLM_URL/key/list"
```

## Como isto foi testado

Ao vivo em 25/12/2026, em Docker, com dados falsos e sem rota de saída, contra as versões da
tabela. Não medido: o
desenho componentizado implantado pelo chart Helm real em Kubernetes (ele foi montado com dois
contêineres da mesma imagem), e o desenho componentizado sem o gateway Rust na frente. As notas
sobre `litellm-gateway`, `litellm-rs` e `litellm-rust` vêm de uma segunda rodada em 28/12/2026
com a 1.1.0.
