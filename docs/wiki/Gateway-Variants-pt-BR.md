# Variantes de gateway

[English](Gateway-Variants.md) | Português (Brasil)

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
| LiteLLM oficial, binário `litellm-gateway` sozinho | mesma imagem, comando `litellm-gateway` | Não suportado | Nada: toda rota responde 501, liveliness inclusive |
| `majiayu000/litellm-rs` | `ghcr.io/majiayu000/litellm-rs:0.11.1` | Não suportado | Nada: é outro produto, com API administrativa própria (`/v1/keys`, `/v1/teams`) e sem master key no sentido do LiteLLM |
| `LiteLLM-Labs/litellm-rust` | compilado do fonte, commit `76f8325` de 25/06/2026 (sem imagem publicada) | Não suportado | Nada: serve só `/health` e `/v1/models`; chaves virtuais, times, limites e orçamentos não existem nele |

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
[ERROR] LiteLLM: /key/list: o endereço em LITELLM_URL responde (HTTP 404), mas não expõe a API
administrativa do LiteLLM. Em implantação dividida em gateway e backend, aponte LITELLM_URL para o
backend (porta 4001). Gateways escritos só em Rust (litellm-gateway rodando sozinho, litellm-rs,
litellm-rust) não têm essa API e não são suportados.
```

- `--status` imprime a mensagem e sai com `2`. O `litellm-gateway` sozinho dá `HTTP 501` no lugar de `HTTP 404`.
- `--once` sai com `1` e `[FAILURE] Não foi possível ler chaves:` seguido do mesmo texto.
- `/healthz` responde `503 LITELLM_UNREACHABLE`, e o cartão do gateway no painel diz OFFLINE.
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
docker logs litellmrtk-sync 2>&1 | grep -F '[ERROR]' | tail -3

# Pergunte ao endereço: 200 = API administrativa, 404 ou 501 = não é servida ali, 401 = master key recusada.
# Rode onde as duas variáveis estão definidas e o endereço resolve (a imagem do sincronizador não tem curl;
# do host da stack de exemplo o proxy é http://127.0.0.1:8083)
curl -s -o /dev/null -w '%{http_code}\n' -H "Authorization: Bearer $LITELLM_MASTER_KEY" "$LITELLM_URL/key/list"
```

## Como isto foi testado

Ao vivo em 25/12/2026, em Docker, com dados falsos e sem rota de saída, contra as versões da
tabela. Não medido: o
desenho componentizado implantado pelo chart Helm real em Kubernetes (ele foi montado com dois
contêineres da mesma imagem), e o desenho componentizado sem o gateway Rust na frente.
