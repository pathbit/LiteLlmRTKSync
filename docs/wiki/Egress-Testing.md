# Testing where the traffic actually leaves from

*(Versão em português ao final.)*

Binding an account to a proxy is easy to configure and hard to verify. The
dashboard shows the binding, the pool test says OK, and none of that answers the
question that matters: **when the proxy goes down, does the gateway stop — or
does it quietly go direct, through the machine's own address, carrying the
account's token?**

The difference between those two answers is the difference between isolation and
the appearance of isolation. This page is a bench that answers it empirically.

---

## The bench

```bash
docker compose -f docker-compose.egress-test.yml up -d
tools/testa_saida_de_rede.sh
docker compose -f docker-compose.egress-test.yml down -v
```

Three containers, none of which touch the internet:

| Container | Address | Role |
| :--- | :--- | :--- |
| `litellmrtk-proxy-a` | `10.77.33.11` | an HTTP proxy |
| `litellmrtk-proxy-b` | `10.77.33.12` | a second one, so "went through *a* proxy" and "went through *this* proxy" can be told apart |
| `litellmrtk-echo` | `10.77.33.20` | the referee: answers with the source address it saw |

The referee is what makes this verifiable. It returns JSON with four keys. The
values below show the shape; they were not captured from a run, because the
bench's Squid image was not started for this page:

```json
{"seen_from": "10.77.33.11", "path": "/via-a", "via": "1.1 squid/6.13", "forwarded_for": "10.77.33.1"}
```

`seen_from` is the whole point — no guessing, no third-party IP service, no
dependency on network luck.

## What the script checks

1. **The bench answers** — the referee and both proxies respond.
2. **Baseline** — with no proxy, the referee sees the machine's address.
3. **Through a proxy** — the referee sees the *proxy's* address instead.
4. **Two proxies, two addresses** — what makes one-account-per-address possible.
5. **Proxy down** — the request must **fail**. If it still succeeds, it went
   direct, and that is the silent leak.
6. **Proxy back** — the egress returns with it.

Step 5 is the only one that separates isolation from its appearance.

## Pointing it at a real gateway

The script as shipped drives `curl`, which verifies the bench itself. To measure
the **gateway's** decision, configure the proxy in the gateway and let it make
the request:

**LiteLLM has no proxy-pool API.** Nothing in the administrative surface this
project reads — see [Architecture](Architecture.md) — registers an egress address,
and there is no per-account binding to configure. What LiteLLM honours is the
process-wide proxy environment of the container it runs in, which means there
is one proxy for the whole instance, and no model and no key gets one of its
own:

```bash
# 1. declare the proxy in the compose, under the litellmrtk-router service.
#    It has to go in the file and not into a running container: a container's
#    environment cannot be changed after it starts.
environment:
  - HTTPS_PROXY=http://10.77.33.11:3128
  - HTTP_PROXY=http://10.77.33.11:3128
  - NO_PROXY=localhost,127.0.0.1,litellmrtk-9router

# 2. recreate it
docker compose -f docker-compose.example.yml up -d --force-recreate litellmrtk-router

# 3. put the gateway on the bench network. After the recreate, not before: the
#    new container joins only the networks the compose file declares.
docker network connect litellmrtksync-egress-net litellmrtk-router

# 4. watch the proxy log while traffic flows
docker logs -f litellmrtk-proxy-a
```

`NO_PROXY` is part of the setting. With the two proxy variables alone, LiteLLM
v1.115.0 did not start: it sent to the proxy the requests meant for its own
database engine on `127.0.0.1`, and the container exited with
`Application startup failed`. The health check of the compose file went to the
proxy as well. `litellmrtk-9router` is in the list because the chain to it is
plain `http://` on the stack's own network: without the name there, the proxy
received those requests, could not resolve the name, and the chat failed. Only
that name was measured. A chain to another stack's gateway (`9rtk-router`,
`omnirtk-router`) is also plain `http://` by name, so by the same reasoning its
name belongs in the list; that was not run. That 9Router is another container:
these variables say nothing about where its own requests to the providers leave
from.

A line like `10.77.33.2 TCP_TUNNEL/200 CONNECT api.provider.com:443` is the
gateway's container address going through the proxy — the setting took effect.
Read the host in that line: LiteLLM v1.115.0 also asks the proxy for
`raw.githubusercontent.com:443`, at start-up for its model price map and once
more at the first request to an `anthropic/` model, for a beta-headers file.
Those requests say nothing about provider traffic. For an `http://` upstream
there is no `CONNECT`:
the proxy receives the request itself, with its full URL.

Then stop the proxy and send traffic again. **If the request still succeeds, the
gateway fell back to direct.**

**LiteLLM v1.115.0 did not fall back** (`ghcr.io/berriai/litellm:main-stable`,
measured on 2026-12-25 and again on 2026-12-26). The roles of the bench were
rebuilt on internal Docker networks, with a fake provider as the referee, which
answered in the provider's format (`litellmrtk-echo` does not). The compose
file and the script above were not run against the gateway, and no real
provider was called. The gateway ran with the environment of
`litellmrtk-router`, the three variables above and a CA bundle that trusts the
bench's `https://` referee:

- **proxy up**: the referee saw the proxy's address, and the proxy logged the
  gateway's container, on `/v1/chat/completions` (streaming or not),
  `/v1/embeddings`, `/v1/responses` and `/v1/messages`, for `openai/` and
  `anthropic/` models, over `http://` and `https://`. The referee's range made
  no difference: private (`10.77.33.0/24`) or not (`198.51.100.0/24`, reserved
  for documentation). Lower-case variable names gave the same result;
- **proxy down** (its container stopped, or running with the port closed): every
  one of those requests failed with `500`, with a connection error in the
  message (`Connection error.`, `Cannot connect to host …`). The gateway's log
  counts two retries; a listener put at the proxy's address accepted 3
  connections per request on most routes, 6 on `/v1/messages` with streaming and
  9 on embeddings. The referee received nothing, not even a TCP connection;
- **proxy back**: the traffic left through it again, with no restart of the
  gateway;
- **the health check** the synchronizer triggers on every cycle while
  `CREDENTIAL_CHECK_ENABLED=1`, the default (`GET /health` makes the gateway
  send one request per model), took the same path. With the proxy down it still
  answered `200`, with every model behind the proxy listed as unhealthy;
- with only one of the two variables set, the scheme alone did not decide. The
  first request to a host followed its scheme: with only `HTTPS_PROXY` an
  `http://` upstream went direct, and with only `HTTP_PROXY` an `https://` one
  did. A later request to the same host over the other scheme repeated that
  first answer on chat for `anthropic/` models and on `/v1/responses`, and the
  health check showed the same mix: with only `HTTPS_PROXY`, an `https://`
  upstream went direct after an `http://` request to the same host. Chat on
  `openai/` models and `/v1/messages` on `anthropic/` models went by scheme in
  either order. Set both variables;
- in `NO_PROXY`, a host name or an exact address went direct. A block
  (`198.51.100.0/24`) did not on chat, embeddings, responses and the health
  check, which kept using the proxy, and did on `/v1/messages` for `anthropic/`
  models, which went direct and kept answering with the proxy down. List names
  and addresses, not blocks.

**One variable undoes all of it.** With `DISABLE_AIOHTTP_TRUST_ENV=True` on the
same container, and the proxy variables still set, every one of those requests
went direct: the referee saw the gateway's own address, the proxy logged no
provider request, and taking the proxy down changed nothing.
`DISABLE_AIOHTTP_TRANSPORT=True`, `AIOHTTP_TRUST_ENV=True`, `LITELLM_HTTP2=True`
and `LITELLM_RUST` (`true` or `false`) did not change the result.

Not measured: a real provider on the internet, the Squid image of the bench and
its log line, a proxy that asks for a password, and the other ways of deploying
LiteLLM listed in [Gateway Variants](Gateway-Variants.md).

One proxy for the whole instance, and never one per account, is the ceiling of
what this setting gives you: what skips it is decided by the destination (the
names and addresses in `NO_PROXY`), and nothing in the administrative surface
this project reads binds an address per account. Five
keys were tried in a model's `litellm_params` (`proxy`, `http_proxy`,
`https_proxy`, `proxy_url`, `proxies`), each pointing at the second proxy: none
changed the path, and on the chat route LiteLLM v1.115.0 forwarded each of them
to the provider inside the request body. So two accounts leaving by two
different addresses is not something you configure inside one instance here —
and whichever arrangement you end up with, this page is how you check that it
really leaves where you think it does.

## What was measured against 9Router

The proxy pool and the `strictProxy` flag do not exist in LiteLLM: they belong to
9Router, which this stack chains to, and the failure mode found there is the
reason this page exists at all. An earlier reading (2026-09-12, gateway version
not recorded) had 9Router's **chat path** dropping `strictProxy` and falling
back to direct on failure, reported upstream as
[decolua/9router#4007](https://github.com/decolua/9router/issues/4007). On
9Router 0.6.5 (measured on 2026-12-25) that did not happen: with the flag on
and the proxy stopped, chat answered `503` and the provider saw no request. The
direct exit is what a pool with the flag off does: chat answered `200`, nothing
in the answer said it went direct, and the only trace was a line in the
gateway's log (`[ProxyFetch] Proxy failed, falling back to direct`). The measurement is
in the [Egress Testing page of 9RTKSync](https://github.com/pathbit/9RTKSync/blob/main/docs/wiki/Egress-Testing.md).

**The LiteLLM result is above**, under *Pointing it at a real gateway*: v1.115.0,
measured on 2026-12-25 and again on 2026-12-26. Another version, or another way
of deploying it, is another measurement — the answer is worth more measured
than assumed.

So: **test the path that carries your traffic, not the one the dashboard offers
you.** They do not ask the same question.

---

# Em português

Vincular uma conta a um proxy é fácil de configurar e difícil de verificar. O
painel mostra o vínculo, o teste do pool diz OK, e nada disso responde à pergunta
que importa: **quando o proxy cai, o gateway para — ou sai em silêncio pelo
endereço da própria máquina, carregando o token da conta?**

A diferença entre essas duas respostas é a diferença entre isolamento e aparência
de isolamento. Esta página é uma bancada que responde isso empiricamente.

## A bancada

```bash
docker compose -f docker-compose.egress-test.yml up -d
tools/testa_saida_de_rede.sh
docker compose -f docker-compose.egress-test.yml down -v
```

Três containers, nenhum deles tocando a internet: dois proxies (para distinguir
"saiu por *um* proxy" de "saiu por *este* proxy") e um **árbitro**, que devolve
em JSON o endereço de origem que enxergou. É o `seen_from` que torna o resultado
verificável, sem palpite e sem depender de serviço de terceiro.

## O que o script verifica

1. **A bancada responde** — o árbitro e os dois proxies atendem.
2. **Linha de base** — sem proxy, o árbitro vê o endereço da máquina.
3. **Com proxy** — o árbitro vê o endereço *do proxy*.
4. **Dois proxies, dois endereços** — o que sustenta uma conta por endereço.
5. **Proxy fora do ar** — a requisição tem de **falhar**. Se ainda for atendida,
   ela saiu direto, e esse é o vazamento silencioso.
6. **Proxy de volta** — a saída volta com ele.

O passo 5 é o único que separa isolamento de aparência de isolamento.

## Apontando para um gateway real

O script, como vem, dirige o `curl` — isso verifica a bancada. Para medir a
decisão **do gateway**, configure o proxy nele e deixe-o fazer a requisição.

**O LiteLLM não tem API de proxy pool.** Nada na superfície administrativa que
este projeto lê — veja [Arquitetura](Architecture.md) — cadastra endereço de saída,
e não há vínculo por conta para configurar. O que o LiteLLM respeita é o proxy
declarado no ambiente do container, que vale para o processo inteiro: há um
proxy só para a instância, e nenhum modelo e nenhuma chave tem o seu. Declare
`HTTPS_PROXY`, `HTTP_PROXY` e `NO_PROXY=localhost,127.0.0.1,litellmrtk-9router`
no serviço `litellmrtk-router` dentro do compose (não dá para mudar o ambiente
de um container já em pé) e recrie-o. Só então conecte `litellmrtk-router` à
rede `litellmrtksync-egress-net` — depois de recriar, não antes: o container
novo entra apenas nas redes que o compose declara. Por fim, acompanhe
`docker logs -f litellmrtk-proxy-a`.

O `NO_PROXY` faz parte do ajuste. Só com as duas variáveis de proxy, o LiteLLM
v1.115.0 não subiu: mandou para o proxy os pedidos destinados ao próprio motor
de banco em `127.0.0.1`, e o container saiu com `Application startup failed`. A
verificação de saúde do compose também foi para o proxy. O `litellmrtk-9router`
está na lista porque o encadeamento até ele é `http://` simples na rede da
própria stack: sem o nome ali, o proxy recebeu esses pedidos, não resolveu o
nome, e o chat falhou. Só esse nome foi medido. O encadeamento com o gateway de
outra stack (`9rtk-router`, `omnirtk-router`) também é `http://` simples por
nome, então pelo mesmo raciocínio o nome dele entra na lista; isso não foi
executado. Esse 9Router é outro container: estas variáveis não dizem nada sobre
por onde saem os pedidos dele aos provedores.

Uma linha como `10.77.33.2 TCP_TUNNEL/200 CONNECT api.provider.com:443` é o
endereço do container do gateway passando pelo proxy — o ajuste pegou. Leia o
host dessa linha: o LiteLLM v1.115.0 também pede ao proxy
`raw.githubusercontent.com:443`, ao subir, o mapa de preços dos modelos, e mais
uma vez no primeiro pedido a um modelo `anthropic/`, um arquivo de cabeçalhos
beta. Esses pedidos não dizem nada sobre o tráfego de provedor. Para um destino
`http://` não há
`CONNECT`: o proxy recebe o próprio pedido, com a URL inteira.

Depois derrube o proxy e gere tráfego de novo. **Se a requisição ainda for
atendida, o gateway caiu para saída direta.**

**O LiteLLM v1.115.0 não caiu para saída direta**
(`ghcr.io/berriai/litellm:main-stable`, medido em 25/12/2026 e de novo em
26/12/2026). Os papéis da bancada foram refeitos em redes Docker internas, com
um provedor falso fazendo de árbitro, que respondia no formato do provedor (o
`litellmrtk-echo` não responde assim). O compose e o script acima não foram
executados contra o gateway, e nenhum provedor real foi chamado. O gateway rodou
com o ambiente do `litellmrtk-router`, as três variáveis acima e um pacote de autoridades
certificadoras que confia no árbitro `https://` da bancada:

- **proxy no ar**: o árbitro viu o endereço do proxy, e o proxy registrou o
  container do gateway, em `/v1/chat/completions` (com ou sem streaming),
  `/v1/embeddings`, `/v1/responses` e `/v1/messages`, para modelos `openai/` e
  `anthropic/`, por `http://` e por `https://`. A faixa do árbitro não fez
  diferença: privada (`10.77.33.0/24`) ou não (`198.51.100.0/24`, reservada
  para documentação). Nomes de variável em minúsculas deram o mesmo resultado;
- **proxy fora do ar** (o container dele parado, ou rodando com a porta
  fechada): cada um desses pedidos falhou com `500`, com erro de conexão na
  mensagem (`Connection error.`, `Cannot connect to host …`). O log do gateway
  conta duas novas tentativas; um ouvinte posto no endereço do proxy aceitou 3
  conexões por pedido na maioria das rotas, 6 em `/v1/messages` com streaming e
  9 em embeddings. O árbitro não recebeu nada, nem uma conexão TCP;
- **proxy de volta**: o tráfego voltou a sair por ele, sem reiniciar o gateway;
- **a verificação de saúde** que o sincronizador dispara a cada ciclo enquanto
  `CREDENTIAL_CHECK_ENABLED=1`, o padrão (`GET /health` faz o gateway enviar um
  pedido por modelo), seguiu o mesmo caminho. Com o proxy fora do ar ela ainda
  respondeu `200`, com todo modelo atrás do proxy listado como não saudável;
- só com uma das duas variáveis, o esquema sozinho não decidiu. O primeiro
  pedido a um host seguiu o esquema dele: só com `HTTPS_PROXY` um destino
  `http://` saiu direto, e só com `HTTP_PROXY` saiu direto um `https://`. Um
  pedido posterior ao mesmo host pelo outro esquema repetiu essa primeira
  resposta no chat de modelos `anthropic/` e em `/v1/responses`, e a
  verificação de saúde mostrou a mesma mistura: só com `HTTPS_PROXY`, um
  destino `https://` saiu direto depois de um pedido `http://` ao mesmo host.
  O chat de modelos `openai/` e `/v1/messages` em modelos `anthropic/` seguiram
  o esquema nas duas ordens. Declare as duas variáveis;
- no `NO_PROXY`, um nome de host ou um endereço exato saiu direto. Um bloco
  (`198.51.100.0/24`) não saiu direto no chat, em embeddings, em responses e na
  verificação de saúde, que continuaram usando o proxy, e saiu direto em
  `/v1/messages` para modelos `anthropic/`, que continuou respondendo com o
  proxy fora do ar. Liste nomes e endereços, não blocos.

**Uma variável desfaz tudo isso.** Com `DISABLE_AIOHTTP_TRUST_ENV=True` no mesmo
container, e as variáveis de proxy ainda declaradas, cada um desses pedidos saiu
direto: o árbitro viu o endereço do próprio gateway, o proxy não registrou
nenhum pedido de provedor, e derrubar o proxy não mudou nada.
`DISABLE_AIOHTTP_TRANSPORT=True`, `AIOHTTP_TRUST_ENV=True`, `LITELLM_HTTP2=True`
e `LITELLM_RUST` (`true` ou `false`) não mudaram o resultado.

Não foi medido: um provedor real na internet, a imagem do Squid da bancada e a
linha de log dela, um proxy que pede senha, e as outras formas de implantar o
LiteLLM listadas em [Gateway Variants](Gateway-Variants.md).

Um proxy para a instância inteira, e nunca um por conta, é o teto do que esse
ajuste oferece: o que deixa de passar por ele é decidido pelo destino (os nomes
e endereços do `NO_PROXY`), e nada na superfície administrativa que este projeto
lê vincula endereço por conta. Cinco chaves
foram tentadas no `litellm_params` de um modelo (`proxy`, `http_proxy`,
`https_proxy`, `proxy_url`, `proxies`), cada uma apontando para o segundo proxy:
nenhuma mudou o caminho, e na rota de chat o LiteLLM v1.115.0 repassou cada uma
delas ao provedor dentro do corpo do pedido. Ou seja, duas contas saindo por
endereços diferentes não é coisa que se configure dentro de uma instância aqui.

## O que foi medido contra o 9Router

O proxy pool e a flag `strictProxy` não existem no LiteLLM: são do 9Router, que
esta stack encadeia, e a falha encontrada lá é o motivo desta página existir.
Uma leitura anterior (12/09/2026, versão do gateway não anotada) trazia o
**caminho de chat** do 9Router descartando a `strictProxy` e caindo para saída
direta quando o proxy falha, reportado em
[decolua/9router#4007](https://github.com/decolua/9router/issues/4007). No
9Router 0.6.5 (medido em 25/12/2026) isso não aconteceu: com a flag ligada e o
proxy parado, o chat respondeu `503` e o provedor não viu pedido nenhum. A saída
direta é o que faz o pool com a flag desligada: o chat respondeu `200`, nada na
resposta dizia que ela saiu direto, e o único rastro foi uma linha no log do
gateway (`[ProxyFetch] Proxy failed, falling back to direct`). A medição está na
[página Egress Testing do 9RTKSync](https://github.com/pathbit/9RTKSync/blob/main/docs/wiki/Egress-Testing.md).

**O resultado do LiteLLM está acima**, em *Apontando para um gateway real*:
v1.115.0, medido em 25/12/2026 e de novo em 26/12/2026. Outra versão, ou outra
forma de implantar, é outra medição — a resposta vale mais medida do que
suposta.

Ou seja: **teste o caminho que carrega o seu tráfego, não o que o painel
oferece.** Os dois não fazem a mesma pergunta.
