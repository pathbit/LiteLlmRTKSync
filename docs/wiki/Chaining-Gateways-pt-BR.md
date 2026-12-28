# Encadear gateways: o LiteLLM na frente do 9Router e do OmniRoute

[English](Chaining-Gateways.md) | Português (Brasil) | [Español](Chaining-Gateways-es.md)

O 9Router e o OmniRoute já são roteadores. Cada um escolhe sozinho uma conta e um provedor final.
Então pôr um terceiro proxy na frente só se paga se ele fizer algo que nenhum dos dois faz, e a
resposta honesta é que ele não faz nada quanto a roteamento. O que ele acrescenta acontece **antes**
de a requisição chegar a um gateway.

Esta página mostra como a cadeia é montada e como *provar* que ela funciona. Os comandos e saídas
abaixo foram executados contra as stacks em 13/09/2026, e a parte do 9Router de novo em 14/09/2026.

---

## 0. Esta stack tem o próprio 9Router

A stack roda o gateway dela, `litellmrtk-9router` (`decolua/9router:0.6.5`), com volume e chave
próprios, então subir só esta stack já dá uma cadeia que funciona.

| | porta interna | porta no host | pertence a |
|---|---|---|---|
| `litellmrtk-9router` | `20128` | `8383` | **esta stack** |
| `litellmrtk-router` (LiteLLM) | `4000` | `8083` | esta stack |
| `9rtk-router` | `20128` | `8081` | 9RTKSync |
| `omnirtk-router` | `20128` | `8082` | OmniRTKSync |

* O `api_base` dele é `http://litellmrtk-9router:20128/v1`, resolvido na rede de gestão desta
  stack.
* A rede de inferência compartilhada (`rtk-inference-net`) é só como este proxy alcança um gateway de
  outra stack, ou seja, o OmniRoute. O `litellmrtk-router` ainda a declara, então ela precisa existir
  antes de um `up` (§3.1, §5.7).

`INITIAL_PASSWORD` e `JWT_SECRET` são obrigatórias, sem valor padrão; o `.env.example` as traz
vazias na seção 8.

---

## 1. Por que encadear

Sem a cadeia, quem chama precisa saber qual gateway quer, em que porta ele vive e que dialeto ele
fala. Com ela há um endereço, um dialeto e uma credencial, e a escolha do gateway vira um **nome de
modelo**:

```
$ python3 tools/register_gateways.py --check
gateway models registered on this proxy:
  gateway-omniroute-granite
    model      = openai/openrouter/ibm-granite/granite-4.2-8b
    api_base   = http://omnirtk-router:20128/v1
    credential = gateway-cred-omniroute
    api_key in the response = no (expected)
  gateway-9router-gemini
    model      = openai/gemini/gemini-3.8-flash
    api_base   = http://litellmrtk-9router:20128/v1
    credential = gateway-cred-9router
    api_key in the response = no (expected)
```

Três coisas decorrem disso, e só a primeira é estética:

* **Uma porta só.** Os dois gateways atendem em `127.0.0.1:8083` sob a chave do LiteLLM. Quem chama
  nunca segura `NINEROUTER_API_KEY` nem `OMNIROUTE_API_KEY`: o proxy as guarda, cifradas com
  `LITELLM_SALT_KEY`.
* **Chaves, times e tetos.** Uma chave de gateway é uma credencial com um conjunto de limites. Na
  frente dela, o LiteLLM emite chaves por time cujos limites são verificados quanto à coerência; veja
  [Coerência dos limites](Rate-Limit-Coherence-pt-BR.md). É a capacidade que os gateways
  simplesmente não têm.
* **Contabilidade entre os dois.** Os contadores de gasto e de taxa ficam num lugar só, em vez de um
  por gateway.

O que a cadeia **não** dá de graça é failover. É um recurso do LiteLLM, mas nada o configura aqui, e o
próprio proxy avisa quando um gateway está fora: `Available Model Group Fallbacks=None`. Trate um
modelo encadeado como ponto único de falha até declarar um grupo de fallback.

## 2. Por que duas redes, e nunca uma

Cada stack tem uma rede de **gestão**: o sincronizador dela, o banco dela, o gateway dela. Os gateways
que precisam ser alcançados *entre* stacks compartilham também uma segunda rede, de **inferência**:

```
$ docker network inspect rtk-inference-net --format '{{range .Containers}}{{.Name}} {{end}}'
omnirtk-router 9rtk-router litellmrtk-router
```

Só os roteadores entram nela. Os sincronizadores ficam de fora, porque não têm nada a fazer no
caminho de inferência, e o `litellmrtk-9router` também: ele é membro desta stack, então é alcançado em
casa, e pô-lo numa rede compartilhada só o exporia aos vizinhos sem ganho.

**A rede de inferência existe para o tráfego passar entre stacks.** Sem ela o proxy nem consegue
nomear um gateway que mora em outro lugar; com ela, o nome do serviço resolve:

```
$ docker exec litellmrtk-router python3 -c "..."
  RESOLVE     9rtk-router -> 172.24.0.2
  RESOLVE     omnirtk-router -> 172.24.0.3
  RESOLVE     litellmrtk-db -> 172.22.0.2
```

(O Docker redistribui as sub-redes quando as redes são recriadas: compare os nomes das redes, não os
endereços.)

**A cadeia do 9Router passa pela rede de gestão.** Medido em 14/09/2026:

```
$ docker exec litellmrtk-router python -c "..."
resolve litellmrtk-9router -> 172.24.0.5
GET http://litellmrtk-9router:20128/api/health -> 200 {"ok":true}

$ docker inspect litellmrtk-9router --format '{{json .NetworkSettings.Networks}}'
litellmrtksync-net 172.24.0.5        # e só essa
```

É também por isso que o `api_base` é `http://litellmrtk-9router:20128/v1` e nunca
`http://127.0.0.1:8383`. Dentro do contêiner do proxy, o loopback é o proxy.

**A rede de gestão mantém os nomes de cada stack para si.** Na rede padrão do Docker, o mesmo nome
curto pode resolver para outra stack, e ninguém sabe a qual gateway um painel chegou. Com uma rede por
stack:

```
$ docker exec 9rtk-sync getent hosts <name>
  resolves    9rtk-router
  unresolved  omnirtk-router (rc=2)
  unresolved  litellmrtk-router (rc=2)
```

Cada sincronizador enxerga o próprio gateway e nenhum outro. **Apague a rede de gestão, junte tudo
numa só, e a ambiguidade volta na hora.**

### Diga o que esse isolamento é, e o que não é

É isolamento **por nome**, não por rota. Medido a partir de um sincronizador, por IP em vez de nome de
host:

```
$ docker exec 9rtk-sync python3 -c "..."
  REACHES  omnirtk-router management  172.21.0.2 20128
  blocked  omnirtk-router inference   172.24.0.3 20128 ( TimeoutError )
```

O endereço de gestão responde; o de inferência dá timeout. Repare no sentido disso: **a rede
compartilhada é a que bloqueia.** Ela acrescenta um nome, não um caminho: publicar uma porta já abre o
contêiner para outras bridges, sejam quais forem as redes.

Então a divisão é uma fronteira de correção contra *acidentes*, um painel que de outra forma resolveria
o gateway errado, e não uma fronteira de segurança contra quem usa um IP de propósito. Os dois
roteadores publicam só em `127.0.0.1`, que é o que mantém isso fora da rede da máquina.

## 3. O procedimento, do zero

### 3.1 Criar a rede compartilhada primeiro

O `litellmrtk-router` a declara, mas só para alcançar o **OmniRoute**. Se o OmniRoute não faz parte do
seu cenário, a cadeia do 9Router nesta stack funciona sem nada disso.

Ela é declarada `external: true` nos três composes, de propósito: compartilhada por três stacks, sem
dono, então qualquer stack pode subir primeiro e derrubar uma nunca leva a rede junto. O preço é que
ela precisa existir **antes** do primeiro `up`. Os três repositórios têm o alvo:

```bash
make inference-network      # no 9RTKSync, no OmniRTKSync e no LiteLlmRTKSync
```

```
network rtk-inference-net ready.
```

É idempotente: rodar de novo imprime a mesma linha e não cria nada. O equivalente cru, se você não usa
o Makefile:

```bash
docker network create rtk-inference-net
```

O `make setup` também o executa.

### 3.2 Subir a stack

```bash
docker compose -f docker-compose.example.yml --env-file .env up -d
```

Este único comando entrega a cadeia inteira: proxy, banco, **9Router** e sincronizador. Suba também a
stack do OmniRTKSync só se quiser a perna do OmniRoute.

Antes de rodá-lo, preencha `INITIAL_PASSWORD` e `JWT_SECRET` no `.env`. Elas não têm padrão de
propósito, e a recusa nomeia a variável, nunca um valor:

```
$ docker compose -f docker-compose.example.yml config -q
error while interpolating services.litellmrtk-9router.environment.[]: required
variable INITIAL_PASSWORD is missing a value: set INITIAL_PASSWORD in .env
error while interpolating services.litellmrtk-9router.environment.[]: required
variable JWT_SECRET is missing a value: set JWT_SECRET in .env (openssl rand -hex 32)
```

Com as duas preenchidas, o gateway sobe e se declara saudável pelo próprio `/api/health`, e não por
`/dashboard`, que responde `307` e deixaria passar por saudável um gateway que só sabe redirecionar:

```
$ docker ps --filter name=litellmrtk-9router
litellmrtk-9router  decolua/9router:0.6.5  127.0.0.1:8383->20128/tcp  Up 11 seconds (healthy)

$ curl -s http://127.0.0.1:8383/api/health
{"ok":true}
```

### 3.3 Cadastrar ao menos uma conta em cada gateway

Um gateway recém-instalado não roteia nada, porque não tem conta *para onde* rotear, e os ids de modelo
do próximo passo não vão existir. Isso é feito no painel de cada gateway (`127.0.0.1:8383` para o
9Router desta stack, `127.0.0.1:8082` para o OmniRoute).

O log do 9Router nomeia a conta em uso em cada requisição, como `ACC:<account>`, que é o que faz a
prova do §4 identificar a *instância*, e não só a imagem.

Medido num `litellmrtk-9router` recém-criado. Sessão de painel primeiro (`POST /api/auth/login` com o
`INITIAL_PASSWORD`; a sessão volta no cookie `auth_token`), depois o `POST /api/providers` do próprio
gateway, com `{"provider","authType","name","apiKey",...}`; o campo da chave se chama `apiKey`:

```
dashboard login -> HTTP 200; cookies: ['auth_token']
providers already registered: (none)
gemini account created -> HTTP 201; key AQ.Ab8*** (len=53)
```

### 3.4 Emitir uma chave por gateway

Cada gateway valida a chave dele contra o próprio banco local. Elas não são intercambiáveis, por isso
são duas variáveis. O 9Router 0.6.5 respondeu `401` ao proxy sem a chave dele; o OmniRoute 3.8.56
atendeu chat sem chave enquanto `REQUIRE_API_KEY` estava em `false` (§5.3). O compose de exemplo dele
traz `true`. Este é o único passo manual do caminho inteiro, então vale ser preciso.

As rotas de chave exigem um **cookie de sessão de painel**, não um header bearer:

```
$ curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8383/api/keys   -> 401
$ curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8082/api/keys   -> 401
```

A sessão vem do `POST /api/auth/login` do próprio gateway, com a senha no corpo; no gateway ela volta
como um cookie chamado `auth_token`:

```
gateway 9rtk-router (127.0.0.1:8081)
POST /api/auth/login -> HTTP 200 | body: {"success":true,"mustChangePassword":false}
session cookies received: ['auth_token']
```

Com esse cookie, o `GET /api/keys` do gateway lista o que existe, e o valor da chave fica num campo
chamado `key`, medido contra o 9Router:

```
gateway 9rtk-router (127.0.0.1:8081)
GET /api/keys WITH session -> HTTP 200 | keys: 2
   id=ddc65e6b…  name='Default Key'     fields=['createdAt','id','isActive','key','machineId','name']
   id=487eb9dd…  name='litellm-bridge'  fields=['createdAt','id','isActive','key','machineId','name']
```

Nessa mesma sessão do gateway, criar uma é `POST /api/keys` com `{"name": "litellm-bridge"}`; o painel
faz a mesma coisa. Medido no `litellmrtk-9router`:

```
key 'litellm-bridge' created -> HTTP 201
key value: sk-0fe*** (len=35)
NINEROUTER_API_KEY written to .env (gitignored)
```

Grave o valor em `LiteLlmRTKSync/.env` **no mesmo passo** em que o cria:

```
NINEROUTER_API_KEY=sk-...
OMNIROUTE_API_KEY=sk-...
```

Faça isso com um script que lê e escreve o arquivo, não com `sed` na linha de comando: um argumento
aparece no `ps` e no histórico do shell.

Não foi conferido aqui: se o painel do OmniRoute mostra o valor da chave uma vez só. Na dúvida, salve-o
no `.env` antes de fechar a tela.

### 3.5 Achar um id de modelo que o gateway realmente sirva

Liste o catálogo com a chave que você acabou de emitir:

```
9Router    /v1/models WITH key -> HTTP 200  bytes=18751
OmniRoute  /v1/models WITH key -> HTTP 200  bytes=683123
```

Um gateway com exatamente uma conta tem um catálogo do tamanho dela, o que mostra o ponto melhor do
que um grande: este é o `litellmrtk-9router` logo depois da única conta Gemini do §3.3:

```
GET /v1/models -> 200 | models: 8
with 'flash' in the id: ['gemini/gemini-3.8-flash', 'gemini/gemini-3.7-flash', ...]
```

Não pare aí. Veja o §5.1: estar no catálogo não significa ser servido.

### 3.6 Cadastrar os gateways como provedores

```bash
python3 tools/register_gateways.py
```

Numa instalação limpa, onde ainda não existem nem a credencial nem o modelo:

```
[9router] → http://litellmrtk-9router:20128/v1
  key NINEROUTER_API_KEY = sk-0fe*** (len=35)
  + credential 'gateway-cred-9router' created from NINEROUTER_API_KEY
  + model 'gateway-9router-gemini' created → openai/gemini/gemini-3.8-flash

[omniroute] → http://omnirtk-router:20128/v1
  key OMNIROUTE_API_KEY = sk-cf2*** (len=35)
  + credential 'gateway-cred-omniroute' created from OMNIROUTE_API_KEY
  + model 'gateway-omniroute-granite' created → openai/openrouter/ibm-granite/granite-4.2-8b

2 model(s) created in this run.
```

Ele lê as duas chaves do ambiente, nunca do `argv` (um argumento de linha de comando aparece no `ps` e
no histórico do shell), e nunca imprime um valor, só o prefixo e o tamanho. É seguro rodar de novo: não
cria um segundo modelo, atualiza cada credencial com a chave atual e recria um modelo cujo `api_base`
mudou. `--dry-run` mostra o que faria, e `--check`, o que está cadastrado.

## 4. Como testar — e qual prova vale de verdade

```bash
python3 tools/register_gateways.py --probe
```

Para cada gateway, ele confere a chave contra `/v1/models`, faz uma chamada de chat e imprime o comando
que mostra o rastro no log desse gateway. **Essa saída não é a prova.** É o convite para ir buscá-la.

### A prova que não vale

Uma resposta bonita do LiteLLM só diz que *alguma coisa* respondeu. Sozinha, ela não exclui uma resposta
em cache, um fallback para outro provedor nem um segundo deployment com o mesmo nome. E no OmniRoute
vale ainda menos do que parece: veja o §5.2, em que uma chamada **sem chave nenhuma** devolve HTTP 200.

### A prova que vale: a linha no log do próprio gateway

Mande um nonce único, anote o relógio do host em UTC e depois leia o log do gateway com
`docker logs -t`. O carimbo de dentro do app usa o fuso do contêiner; só o `-t` dá algo comparável.

**A versão mais afiada desse teste** mostra que a stack é autossuficiente: rode a chamada e depois faça o
grep na *mesma* janela nos dois 9Routers. Medido em 14/09/2026, janela abrindo em `01:04:01Z`:

```
$ python3 tools/register_gateways.py --probe
[9router] calling 'gateway-9router-gemini' …
  ✓ credential accepted by the gateway (/v1/models)
  ✓ HTTP 200 · content: 'PROOF-9ROUTER'
    check on the gateway:  docker logs litellmrtk-9router --since 2m | tail -20

$ docker logs -t litellmrtk-9router --since 3m | grep -iE "gemini|DONE"
2026-09-14T01:04:01.927Z [01:04:01] 🟢 ▶ POST gemini/gemini-3.8-flash → gemini/gemini-3.8-flash
                                    · FMT: openai→gemini · 1 MSG · ACC:Google AI Studio (LiteLlmRTKSync)
2026-09-14T01:04:03.306Z [01:04:03] 🟢 📊 DONE 1405ms · IN 15 · OUT 6

$ docker logs -t 9rtk-router --since 3m | grep -iE "gemini|DONE"
(nothing)
```

Três coisas tornam isso conclusivo. O **horário** casa no décimo de segundo. O **nome da conta** é
`Google AI Studio (LiteLlmRTKSync)`, a criada no §3.3, no gateway *desta* stack e em nenhum outro. E o
log do vizinho está **vazio na mesma janela**, que é o que descarta a resposta ter vindo do vizinho.

O proxy diz a mesma coisa num cabeçalho, mais barato de conferir do que um log:

```
x-litellm-model-api-base: http://litellmrtk-9router:20128/v1
x-litellm-model-id: gateway-9router-gemini
content: 'PROOF-HEADER'
```

Sem um nome de conta único, case três coisas independentes entre a resposta do proxy e a linha no log do
gateway: o horário, a duração e a contagem de tokens.

No OmniRoute, o log traz o id da chave:

```
$ docker logs -t omnirtk-router --since 3m | grep -iE "apiKeyId|POST /v1/chat"
2026-09-13T20:04:07.123211341Z [SKILLS_INJECTION] {"apiKeyId":"11e94a34-efa5-4b9c-8c84-3e8c243633df",...}
2026-09-13T20:04:07.136928716Z ... "msg":"📥 POST /v1/chat/completions | openrouter/ibm-granite/granite-4.2-8b | 1 msgs"
```

Esse `apiKeyId` é a chave criada para esta ponte. É a única coisa no OmniRoute que prova que a credencial
foi usada.

### O teste decisivo: tirar o gateway do ar

Se a resposta sobrevive ao gateway fora do ar, ela nunca veio do gateway. Pare-o
(`docker stop litellmrtk-9router`), chame de novo e depois suba-o. Com o gateway da cadeia parado, a
chamada devolveu `HTTP=500` depois de 26,016 s com `Available Model Group Fallbacks=None`: a resposta
sumiu, e nada a serviu em silêncio. Guarde os **26 segundos**: uma chamada encadeada que parece travar
costuma ser um gateway fora do ar, não um modelo lento.

## 5. O que dá errado, e o que você vai ver

### 5.1 Um id de modelo no catálogo não é um modelo que o gateway serve

Esta é a armadilha que mais vale conhecer. O catálogo do OmniRoute anuncia 1749 ids, e
`groq/llama-3.3-70b-versatile` é um deles:

```
total ids in the catalog: 1749
contains 'groq/llama-3.3-70b-versatile'? True
```

Peça-o pelo caminho de inferência e ele é recusado, com chave válida ou sem:

```
groq/llama-3.3-70b-versatile -> HTTP 400
{"error":{"message":"Model 'llama-3.3-70b-versatile' is not available in the
 active live catalog for provider 'groq'.","code":"bad_request"}}
```

Anúncio e serviço são duas listas diferentes. **Sempre mande uma chamada real a um id antes de fixá-lo.**
O `openrouter/ibm-granite/granite-4.2-8b` foi escolhido aqui porque respondeu três vezes em três, exato.

### 5.2 No OmniRoute, HTTP 200 não quer dizer que a sua chave funcionou

O 9Router recusa uma chave anônima ou errada no caminho de chat:

```
9router  /v1/chat/completions  no key      -> 401 {"error":"API key required for remote API access"}
9router  /v1/chat/completions  BOGUS key   -> 401
```

O OmniRoute, com `REQUIRE_API_KEY=false`, não: a inferência é aberta:

```
omniroute /v1/chat/completions no key -> HTTP 200
```

Medido numa janela de log limpa, uma chamada sem chave deixa uma linha de requisição e **nenhum rastro de
credencial**:

```
  baseline (empty window) POST chat: 0
  omniroute no key -> HTTP 200
  POST chat in the window : 1
  apiKeyId in the window  : 0
```

Ou seja, uma chamada de chat bem-sucedida não diz nada sobre a `OMNIROUTE_API_KEY`: vazia, errada ou
revogada, ela ainda responde 200, e o único sinal é o `apiKeyId` ausente. É por isso que o `--probe`
pergunta ao `/v1/models` antes de conversar.

**O endpoint que de fato prova a chave é `/v1/models`**, e ele se comporta igual nos dois gateways:

```
9router   /v1/models no key -> 401      BOGUS key -> 401      the key -> 200
omniroute /v1/models no key -> 401      BOGUS key -> 401      the key -> 200
```

Use-o, e não uma chamada de chat, sempre que a pergunta for "essa chave presta?".

### 5.3 `REQUIRE_API_KEY=false`: nada no 9Router, sem chave no OmniRoute

A flag parece permissão para pular a chave. No 9Router não é, e no 0.6.5 ela não é nada: a variável não
mudou resposta nenhuma. Um vizinho numa rede Docker foi tratado como remoto nos caminhos que o proxy
chama e recebeu `401` sem chave válida em todo estado dos ajustes do gateway. A mensagem diz isso,
*remote*:

```
401  {"error":"API key required for remote API access"}
```

O proxy chega ao gateway como vizinho de contêiner, então é sempre remoto e sempre precisa de chave,
diga a flag o que disser. O que existe é o ajuste `Require API key` do próprio gateway, ligado num volume
novo. Deixe-o ligado: com ele desligado, o chat foi atendido sem chave no loopback do próprio gateway.

No OmniRoute a variável é real, a não ser que a mesma flag tenha sido gravada no banco do gateway, que
vence a variável. No 3.8.56, com `REQUIRE_API_KEY=false`, o chat foi atendido a um contêiner vizinho sem
chave, e com chave inválida, enquanto o `/v1/models`, com o login do gateway ligado, que é como ele sobe,
continuou respondendo `401`. O proxy apresenta a chave dele de qualquer jeito, mas todos os outros
contêineres da rede compartilhada também alcançam esse gateway: faça-o exigir a chave. Como fazer, e as
duas medições, estão nas páginas de acesso remoto do
[9RTKSync](https://github.com/pathbit/9RTKSync/blob/main/docs/wiki/Remote-Access-pt-BR.md)
e do [OmniRTKSync](https://github.com/pathbit/OmniRTKSync/blob/main/docs/wiki/Remote-Access-pt-BR.md).

### 5.4 Uma chave rotacionada só chega ao proxy quando você roda o script de novo

O proxy guarda a própria cópia cifrada da chave de cada gateway. Troque a chave (à mão, ou porque um
`docker compose down -v` destruiu o banco do gateway e você emitiu outra) e o proxy continua mandando a
antiga: o 9Router responde 401; o OmniRoute, pelo §5.2, pode nem reclamar. Ponha o valor novo no `.env`,
exporte-o e rode `register_gateways.py` de novo: ele recria a credencial. Depois confira com
`/v1/models`.

### 5.5 Renomear um modelo deixa o antigo cadastrado

O script acha um modelo pelo nome e usa esse nome como `model_info.id`. Renomeie um modelo no script e o
novo é adicionado enquanto o antigo fica. Apague o antigo com `POST /model/delete` e
`{"id": "<old name>"}`.

### 5.6 `max_tokens` é um orçamento que o raciocínio come primeiro

Um modelo de raciocínio gasta o orçamento de saída pensando antes de escrever qualquer coisa. Com 40
tokens a resposta voltou **vazia**, o que se lê exatamente como uma integração quebrada e não é:

```
max_tokens=40   HTTP 200 finish=length  content=''
                reasoning_tokens=41
max_tokens=200  HTTP 200 finish=stop    content='PROOF-OMNIROUTE'
                reasoning_tokens=86  completion_tokens=96
```

`content` vazio junto de `finish_reason: length` quer dizer que o orçamento acabou durante o raciocínio.
Aumente o `max_tokens`; o transporte nunca foi o problema.

### 5.7 Num clone limpo, todo `up` falha até a rede existir

A rede é `external: true` nas três stacks, então o `docker compose up` para em
`network rtk-inference-net declared as external, but could not be found`. Rode
`make inference-network` (§3.1) antes. Se você abrir mão da perna do OmniRoute, pode tirar a declaração do
`litellmrtk-router`, e essa falha vai junto.

### 5.8 Um modelo combo é um teste ruim

O `auto/best-fast` do OmniRoute deixa o gateway escolher a conta e o provedor, o que é certo em produção
e errado num teste. Quatro chamadas idênticas, mesmo prompt, mesmos parâmetros:

```
1) served=inference-net/schematron-v2-turbo  finish=stop  content='{\n  "result": "PROOF-OMNIROUTE"\n}'
2) served=inference-net/schematron-v2-turbo  finish=stop  content='PROOF-OMNIROUTE'
3) served=inference-net/schematron-v2-turbo  finish=stop  content='PROOF-OMNIROUTE'
4) served=inference-net/schematron-v2-turbo  finish=stop  content='**Result:**  \nThe provided text contains no information that matches the re…'
```

O combo resolveu todas as vezes para um modelo de **extração**, e mesmo assim só duas das quatro
respostas bateram exatamente: uma veio embrulhada em JSON, outra foi uma recusa no estilo de extração. Um
teste que falha assim não mede a integração, mede o sorteio, e produz falsos negativos (transporte certo,
texto diferente) com a mesma facilidade que falsos positivos. Cadastre um id concreto para testar e use o
combo para o tráfego real.
