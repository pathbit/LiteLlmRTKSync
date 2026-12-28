# Encadear gateways: o LiteLLM na frente do 9Router e do OmniRoute

[English](Chaining-Gateways.md) | Português (Brasil)

9Router e OmniRoute já são roteadores — cada um escolhe conta e provedor sozinho.
Pôr um terceiro proxy na frente só se paga se ele fizer algo que nenhum dos dois
faz, e a resposta honesta é que ele não faz nada quanto a roteamento. O que ele
acrescenta acontece **antes** de a requisição chegar ao gateway.

Os comandos e saídas abaixo foram executados contra as stacks em 13/09/2026, e a parte do
9Router de novo em 14/09/2026.

## 0. Esta stack tem o próprio 9Router

A stack sobe o gateway dela, `litellmrtk-9router` (`decolua/9router:0.6.5`), com volume e chave
próprios, então subir só esta stack já dá uma cadeia que funciona.

| | porta interna | porta no host | pertence a |
|---|---|---|---|
| `litellmrtk-9router` | `20128` | `8383` | **esta stack** |
| `litellmrtk-router` (LiteLLM) | `4000` | `8083` | esta stack |
| `9rtk-router` | `20128` | `8081` | 9RTKSync |
| `omnirtk-router` | `20128` | `8082` | OmniRTKSync |

* O `api_base` dele é `http://litellmrtk-9router:20128/v1`, resolvido na rede de gestão desta stack.
* A rede de inferência compartilhada (`rtk-inference-net`) é só como este proxy alcança um gateway
  de outra stack, ou seja, o OmniRoute. O `litellmrtk-router` ainda a declara, então ela precisa
  existir antes de um `up` (passo 1 e §5.7).

`INITIAL_PASSWORD` e `JWT_SECRET` são obrigatórias, sem valor padrão; o `.env.example` as traz
vazias na seção 8.

## 1. Por que encadear

Sem a cadeia, quem chama precisa saber qual gateway quer, em que porta ele vive e
que dialeto ele fala. Com ela há um endereço, um dialeto e uma credencial, e a
escolha do gateway vira um **nome de modelo** (`gateway-9router-gemini`,
`gateway-omniroute-granite`).

* **Uma porta só.** Os dois gateways atendem em `127.0.0.1:8083` sob a chave do
  LiteLLM. Quem chama nunca segura `NINEROUTER_API_KEY` nem `OMNIROUTE_API_KEY`.
* **Chaves, times e tetos.** Uma chave de gateway é uma credencial com um conjunto
  de limites. Na frente dela, o LiteLLM emite chaves por time com limites
  conferidos — veja [Rate Limit Coherence](Rate-Limit-Coherence.md). É a capacidade
  que os gateways não têm.
* **Contabilidade num lugar só**, em vez de uma por gateway.

O que a cadeia **não** dá de graça é failover. Existe no LiteLLM, mas nada o
configura aqui, e o próprio proxy avisa: `Available Model Group Fallbacks=None`.

## 2. Por que são duas redes, e nunca uma

Cada stack tem sua rede de **gestão**. Os routers que precisam ser alcançados
*entre* stacks compartilham uma segunda rede, de **inferência**
(`omnirtk-router 9rtk-router litellmrtk-router`). Os sincronizadores ficam de
fora — e o `litellmrtk-9router` também: ele é de casa, e pô-lo
numa rede compartilhada só o exporia aos vizinhos sem dar nada em troca.

**A de inferência existe para o tráfego passar entre stacks.** Sem ela o proxy nem
nomeia um gateway que mora em outro lugar; com ela, `omnirtk-router ->
172.24.0.3` resolve de dentro do container.

**A cadeia do 9Router passa pela rede de gestão.** Medido em 14/09/2026:

```
$ docker exec litellmrtk-router python -c "..."
resolve litellmrtk-9router -> 172.24.0.5
GET http://litellmrtk-9router:20128/api/health -> 200 {"ok":true}

$ docker inspect litellmrtk-9router --format '{{json .NetworkSettings.Networks}}'
litellmrtksync-net 172.24.0.5        # e só essa
```

É por isso que `api_base` é `http://litellmrtk-9router:20128/v1` e nunca
`http://127.0.0.1:8383` — dentro do container do proxy, o loopback é o proxy.

**A rede de gestão mantém os nomes de cada stack para si.** Na rede default do Docker o mesmo
nome curto pode resolver para outra stack, e ninguém sabe a qual gateway um painel chegou. Com uma
rede por stack, `9rtk-sync` resolve `9rtk-router` e **não** resolve `omnirtk-router` nem
`litellmrtk-router`. **Juntar tudo numa rede só traz a ambiguidade de volta.**

### O que esse isolamento é, e o que não é

É isolamento **por nome**, não por rota. Medido por IP a partir de um
sincronizador, o endereço de *gestão* do irmão responde (`172.21.0.2:20128`) e o
de *inferência* dá timeout (`172.24.0.3:20128`). Repare no sentido: **a rede
compartilhada é a que bloqueia.** Ela acrescenta um nome, não um caminho: publicar
porta já abre o container para outras bridges, seja qual for a rede.

Ou seja: é fronteira de correção contra **acidente** — um painel que resolveria o
gateway errado — e não fronteira de segurança contra quem use IP de propósito.
Os dois routers publicam só em `127.0.0.1`.

## 3. O procedimento, do zero

0. **Preencher `INITIAL_PASSWORD` e `JWT_SECRET` no `.env`.** Sem elas o compose
   recusa subir, e a recusa nomeia a variável, nunca um valor:

   ```
   $ docker compose -f docker-compose.example.yml config -q
   error while interpolating services.litellmrtk-9router.environment.[]: required
   variable INITIAL_PASSWORD is missing a value: defina INITIAL_PASSWORD no .env
   ```

1. **Criar a rede de inferência**, se você for usar o OmniRoute. Ela é só para
   isso: a cadeia do 9Router desta stack não depende dela. Ela é
   `external: true` de propósito — compartilhada e de ninguém, então qualquer
   stack pode subir primeiro e derrubar uma não leva a rede junto. O preço é
   precisar existir antes do primeiro `up`. Os três repositórios têm o alvo:

   ```bash
   make inference-network
   ```

   Imprime `rede rtk-inference-net pronta.` e é idempotente. O equivalente cru é
   `docker network create rtk-inference-net`, e o `make setup` também o executa.

2. **Subir a stack** com `docker compose ... up -d`. Um comando só entrega a
   cadeia inteira — proxy, banco, **9Router** e sincronizador. O gateway sobe
   saudável pelo próprio `/api/health` (e não por `/dashboard`, que responde 307
   e deixaria passar por saudável um gateway que só sabe redirecionar):

   ```
   litellmrtk-9router  decolua/9router:0.6.5  127.0.0.1:8383->20128/tcp  Up 11 seconds (healthy)
   $ curl -s http://127.0.0.1:8383/api/health
   {"ok":true}
   ```

3. **Cadastrar ao menos uma conta em cada gateway**, pelo painel de cada um
   (`127.0.0.1:8383` para o 9Router desta stack, `127.0.0.1:8082` para o
   OmniRoute). Gateway recém-instalado não roteia nada, e os ids de modelo do
   passo 5 não existem. Medido num `litellmrtk-9router` recém-criado: sessão de
   painel primeiro
   (`POST /api/auth/login` com o `INITIAL_PASSWORD`; a sessão volta no cookie
   `auth_token`), depois o `POST /api/providers` do próprio gateway, em que o
   campo da chave se chama `apiKey`:

   ```
   login no painel -> HTTP 200; cookies: ['auth_token']
   provedores ja cadastrados: (nenhum)
   conta gemini criada -> HTTP 201; chave AQ.Ab8*** (len=53)
   ```

4. **Emitir uma chave em cada gateway.** As duas são validadas contra o banco
   local de cada um: não são intercambiáveis, por isso são duas variáveis. O
   9Router 0.6.5 respondeu `401` ao proxy sem a chave dele; o OmniRoute 3.8.56
   atendeu chat sem chave enquanto `REQUIRE_API_KEY` estava em `false` (§5.3).
   O compose de exemplo dele traz `true`. As rotas de chave exigem
   **sessão de painel**, não header: sem
   sessão, o `/api/keys` do 9Router e o do OmniRoute respondem 401. Grave em
   `LiteLlmRTKSync/.env` no mesmo passo (não foi conferido se o painel do OmniRoute mostra a chave
   uma vez só). Grave com um script que lê e
   escreve o arquivo, não com `sed` na linha de comando — argumento aparece em
   `ps` e no histórico.

   ```
   chave 'litellm-bridge' criada -> HTTP 201
   valor da chave: sk-0fe*** (len=35)
   NINEROUTER_API_KEY gravada no .env (gitignored)
   ```

5. **Achar um id de modelo que o gateway sirva**, listando `/v1/models` com a
   chave (9Router devolveu 18751 bytes; OmniRoute, 683123). Um gateway com uma
   conta só tem catálogo do tamanho dela, e isso mostra melhor o ponto: o
   `litellmrtk-9router`, logo depois da única conta Gemini do passo 3, devolveu
   `modelos: 8`, entre eles o `gemini/gemini-3.8-flash` que é usado aqui. Não
   pare aí — veja §5.1.

6. **Cadastrar**, com `python3 tools/register_gateways.py`. Ele lê as duas chaves do ambiente, nunca
   de `argv` — argumento aparece em `ps` e no histórico — e nunca imprime o valor, só prefixo e
   tamanho. É seguro rodar de novo: não cria um segundo modelo, atualiza cada credencial com a
   chave atual e recria um modelo cujo `api_base` mudou. `--dry-run` mostra o que faria, e `--check`
   o que está cadastrado.

## 4. Como testar — e qual prova vale

`python3 tools/register_gateways.py --probe` confere cada chave em `/v1/models`, faz uma chamada de
chat em cada gateway e imprime o comando que mostra o rastro no log. **Essa saída não é a prova** —
é o convite para ir buscá-la.

**A prova que não vale:** uma resposta bonita do LiteLLM só diz que *alguma coisa*
respondeu. Sozinha, não exclui cache, fallback para outro provedor nem um segundo
deployment de mesmo nome. E no OmniRoute vale ainda menos do que parece — lá uma
chamada **sem chave nenhuma** devolve HTTP 200 (§5.2).

**A prova que vale é a linha no log do gateway.** Mande um nonce único, anote o
relógio do host em UTC e leia com `docker logs -t` — o carimbo do app é o fuso do
container. Sem um nome de conta
único, case três coisas independentes entre a resposta do proxy e a linha no log: horário, duração
e contagem de tokens. O cabeçalho `x-litellm-model-api-base` diz para onde foi, e
`x-litellm-attempted-fallbacks: 0` diz que não houve desvio.

**A versão mais afiada desse teste** mostra a stack autossuficiente: rode a chamada e depois faça o mesmo grep,
na mesma janela, nos DOIS 9Routers. Medido em 14/09/2026, janela abrindo em
`01:04:01Z`:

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
(nada)
```

Três coisas tornam isso conclusivo. O **horário** casa no décimo de segundo. O
**nome da conta** é `Google AI Studio (LiteLlmRTKSync)` — a criada no passo 3, no
gateway *desta* stack e em nenhum outro. E o log do vizinho está **vazio na mesma
janela**, que é o que descarta a resposta ter vindo do vizinho.

O proxy diz a mesma coisa num cabeçalho, mais barato de conferir que um log:

```
x-litellm-model-api-base: http://litellmrtk-9router:20128/v1
x-litellm-model-id: gateway-9router-gemini
conteudo: 'PROVA-CABECALHO'
```

No OmniRoute o que casa é o `apiKeyId` (`11e94a34-efa5-4b9c-8c84-3e8c243633df`),
o id da chave criada para esta ponte — a única coisa que prova, lá, que a
credencial foi usada.

**O teste decisivo é tirar o gateway do ar.** Se a resposta sobrevive, ela nunca veio de lá. Pare-o
(`docker stop litellmrtk-9router`), chame de novo e suba-o. Com o gateway da cadeia parado, a
chamada devolveu `HTTP=500` em 26,016 s com `Available Model Group Fallbacks=None`: a resposta
sumiu, e nada a serviu em silêncio. Guarde os **26 segundos**: chamada encadeada que parece travar
costuma ser gateway fora do ar, não modelo lento.

## 5. O que dá errado e não é óbvio

**5.1 Estar no catálogo não é ser servido.** O catálogo do OmniRoute anuncia 1749
ids e contém `groq/llama-3.3-70b-versatile` — mas o caminho de inferência recusa
esse mesmo id com HTTP 400 `Model 'llama-3.3-70b-versatile' is not available in
the active live catalog for provider 'groq'`, com chave válida ou sem. Anúncio e
serviço são listas diferentes: **mande uma chamada real antes de fixar um id.**

**5.2 No OmniRoute, HTTP 200 não quer dizer que sua chave funcionou.** O 9Router
recusa chamada anônima ou com chave falsa (401 nos dois casos). O OmniRoute, com
`REQUIRE_API_KEY=false`, não — a inferência é aberta. Numa janela de log limpa, uma chamada sem chave deixou a
linha de requisição e **nenhum rastro de credencial**: `POST chat na janela: 1`,
`apiKeyId na janela: 0`. Ou seja, uma chamada
de chat bem-sucedida não diz nada sobre a `OMNIROUTE_API_KEY`, e por isso o `--probe` pergunta a
`/v1/models` antes de conversar. **Quem prova a chave é
`/v1/models`**, que responde 401 sem chave e 401 com chave falsa nos **dois**
gateways. Use ele, não uma chamada de chat, quando a pergunta for "esta chave
presta?".

**5.3 `REQUIRE_API_KEY=false`: nada no 9Router, sem chave no OmniRoute.** A flag
parece permissão para pular a chave. No 9Router não é, e no 0.6.5 ela não é nada: a variável não mudou resposta nenhuma. O vizinho
de rede Docker foi tratado como remoto nos caminhos que o proxy chama e recebeu
`401` sem chave válida em todo estado dos ajustes do gateway — e a mensagem diz
isso, *remote*: `{"error":"API key required for remote API access"}`. O proxy chega
como vizinho de container, então é sempre remoto e sempre precisa de chave, diga a
flag o que disser. O que existe é o ajuste `Require API key` do próprio gateway,
ligado num volume novo. Deixe-o ligado: com ele desligado, o chat foi atendido sem
chave no loopback do próprio gateway.

No OmniRoute a variável vale, a não ser que a mesma flag tenha sido gravada no banco
do gateway, que vence a variável. No 3.8.56, com `REQUIRE_API_KEY=false`, o chat foi
atendido a um container vizinho sem chave nenhuma, e com chave inválida, enquanto o
`/v1/models`, com o login do gateway ligado, que é como ele sobe, continuou
respondendo `401`. O proxy apresenta a chave dele de qualquer jeito, mas todo outro
container da rede compartilhada também alcança esse gateway: faça-o exigir a chave.
O como e as duas medições estão nas páginas Remote Access
do [9RTKSync](https://github.com/pathbit/9RTKSync/blob/main/docs/wiki/Remote-Access.md)
e do [OmniRTKSync](https://github.com/pathbit/OmniRTKSync/blob/main/docs/wiki/Remote-Access.md).

**5.4 Chave rotacionada só chega ao proxy quando você roda o script de novo.** O proxy guarda a
própria cópia cifrada da chave de cada gateway. Troque a chave (à mão, ou porque um
`docker compose down -v` destruiu o banco do gateway e você emitiu outra) e o proxy continua
mandando a antiga: o 9Router responde 401; o OmniRoute, pelo §5.2, pode nem reclamar. Ponha o valor
novo no `.env`, exporte-o e rode o `register_gateways.py` de novo: ele recria a credencial. Depois
confira com `/v1/models`.

**5.5 Renomear modelo deixa o antigo cadastrado.** O script acha o modelo pelo nome e usa esse nome
como `model_info.id`. Renomeie um modelo no script e o novo é criado enquanto o antigo fica. Apague
o antigo com `POST /model/delete` e `{"id": "<nome antigo>"}`.

**5.6 `max_tokens` é orçamento que o raciocínio come primeiro.** Com 40, a
resposta voltou **vazia** — 41 tokens gastos pensando, `finish_reason: length` — o
que se lê como integração quebrada sem ser. Com 200 (86 de raciocínio, 96 no
total) a palavra sai inteira. `content` vazio junto de `finish_reason: length`
significa orçamento estourado no raciocínio; aumente o `max_tokens`, o transporte
nunca foi o problema.

**5.7 Em clone limpo, todo `up` falha até a rede existir.** Ela é `external: true` nas três stacks,
então o `docker compose up` para em
`network rtk-inference-net declared as external, but could not be found`. Rode
`make inference-network` antes. Quem abrir mão da perna do OmniRoute pode tirar a declaração do
`litellmrtk-router`, e essa falha vai junto.

**5.8 Modelo combo dá teste ruim.** O `auto/best-fast` deixa o OmniRoute escolher
conta e provedor — ótimo em produção, péssimo em teste: o combo caiu num modelo de
**extração**, que devolveu `{"answer":...}`, uma data sem relação e um texto
divagante antes de ecoar a palavra pedida. Um teste que falha assim não mede a
integração, mede o sorteio. Cadastre um id concreto para testar e deixe o combo
para o tráfego real.
