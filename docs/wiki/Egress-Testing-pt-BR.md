# Testar de onde o tráfego realmente sai

[English](Egress-Testing.md) | Português (Brasil)

Vincular uma conta a um proxy é fácil de configurar e difícil de verificar. O
painel mostra o vínculo, o teste do pool diz OK, e nada disso responde à pergunta
que importa: **quando o proxy cai, o gateway para — ou sai em silêncio pelo
endereço da própria máquina, carregando o token da conta?**

A diferença entre essas duas respostas é a diferença entre isolamento e aparência
de isolamento. Esta página é uma bancada que responde isso empiricamente.

## A bancada

```bash
docker compose -f docker-compose.egress-test.yml up -d
tools/check_egress.sh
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
LiteLLM listadas em [Gateway Variants](Gateway-Variants-pt-BR.md).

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

O proxy pool e a flag `strictProxy` não existem no LiteLLM: são do 9Router, que esta stack
encadeia. No 9Router 0.6.5 (medido em 25/12/2026), com a `strictProxy` ligada e o proxy parado, o
chat respondeu `503` e o provedor não viu pedido nenhum. Com a flag desligada, o chat respondeu
`200` e saiu direto: nada na resposta dizia isso, e o único rastro foi
`[ProxyFetch] Proxy failed, falling back to direct` no log do gateway. Veja a
[página Egress Testing do 9RTKSync](https://github.com/pathbit/9RTKSync/blob/main/docs/wiki/Egress-Testing-pt-BR.md).

**O resultado do LiteLLM está acima**, em *Apontando para um gateway real*:
v1.115.0, medido em 25/12/2026 e de novo em 26/12/2026. Outra versão, ou outra
forma de implantar, é outra medição — a resposta vale mais medida do que
suposta.

Ou seja: **teste o caminho que carrega o seu tráfego, não o que o painel
oferece.** Os dois não fazem a mesma pergunta.
