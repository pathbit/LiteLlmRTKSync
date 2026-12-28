# Acesso remoto: túnel, Tailscale e o que vem antes

[English](Remote-Access.md) | Português (Brasil)

Alcançar o gateway de outra máquina tem três respostas usuais. Elas diferem em
**quem consegue chegar até você**, e a ordem em que você liga as coisas decide se
isso é seguro.

> **Esta página é sobre entrar.** Fazer o tráfego **sair** por um endereço
> escolhido, para que cada conta tenha o seu IP, é outro problema — veja
> [Saída de rede](Egress-Testing-pt-BR.md). O Tailscale aparece nas duas páginas fazendo
> trabalhos diferentes.

## Leia antes de ligar qualquer coisa

O LiteLLM não tem flag de login de painel para ligar. O que segue foi medido no
LiteLLM 1.115.0, iniciado com as variáveis que o compose de exemplo dá a ele, de
um segundo contêiner na rede do proxy:

- Sem chave, e com chave inválida, toda rota de inferência e toda rota
  administrativa testada respondeu `401`.
- Uma chave virtual teve chat, responses, embeddings e messages atendidos. Ela
  também leu `/model/info` (nomes dos modelos e o endereço do upstream) e
  `/health`, que fez o proxy chamar o upstream. As rotas que listam ou criam
  chaves, usuários, times, credenciais e configuração a recusaram. Limitada a
  um modelo, ela ainda passou pela rota de repasse `/mistral` do proxy: com
  `MISTRAL_API_KEY` no ambiente do proxy (o compose de exemplo não a põe lá), um
  pedido cujo corpo não citava modelo, e um `GET`, foram encaminhados com essa
  chave do provedor (o endereço do provedor foi apontado para um upstream falso
  para isso). Um corpo que citava outro modelo recebeu `403`.
- A master key foi aceita nas rotas de inferência e nas administrativas.

Uma master key que abre tudo é **segura enquanto a porta está presa em
`127.0.0.1`**, que é como todo compose daqui a publica: só a sua máquina
alcança.

No instante em que o gateway é exposto, o raciocínio se inverte. Dois detalhes
tornam isso mais sério do que parece:

1. **A master key é o molho de chaves inteiro.** Ela emite chaves virtuais, lê
   todo time, orçamento e modelo, e cadastra novos. Então ela fica no host e cada
   ferramenta recebe a sua chave virtual — uma chave virtual que se revoga é a
   diferença entre um incidente e uma rotação.
2. **A UI do próprio proxy é uma segunda entrada.** Sem `UI_USERNAME` e
   `UI_PASSWORD` definidas, o login aceitou o usuário `admin` com a
   `LITELLM_MASTER_KEY` como senha. Com as duas definidas ele recusou a master
   key, com `admin` e com o usuário configurado, e aceitou só o par
   configurado. Nos dois casos o login bem-sucedido devolveu um token que
   carrega uma chave com o papel `proxy_admin`: essa chave listou e criou
   chaves, cadastrou um modelo, mudou configuração e teve chat atendido. Ela é
   emitida para expirar 24 horas depois do login, e um proxy reiniciado com
   outra `UI_PASSWORD` continuou aceitando-a. Então a senha da UI também
   administra a instalação inteira, e numa URL pública ela é digitada num
   formulário que qualquer um alcança. O compose de exemplo preenche as duas
   variáveis com `DASHBOARD_USER` e `LITELLM_UI_PASSWORD`: a senha do painel deste
   sincronizador não abre o proxy.

O login conta senhas erradas. Depois de seis seguidas para um nome de usuário a
partir de um endereço, ele respondeu `429` com `Retry-After: 300` a esse nome
vindo desse endereço, a senha certa inclusive, até passarem cinco minutos. Outro
endereço continuou entrando, a master key pela API não foi afetada, e
`X-Forwarded-For` não mudou qual endereço era contado. Por um relé que
encaminhava conexões ao proxy, como faz um túnel ou um proxy reverso, todo
cliente chegou com o endereço do relé: seis senhas erradas de um cliente deram
`429` a outro cliente que mandou a certa.

A ordem, portanto, não é preferência:

```
1. uma LITELLM_MASTER_KEY longa e aleatória — não uma palavra escolhida
2. UI_USERNAME e UI_PASSWORD definidas, a senha tão aleatória quanto a master key
3. uma chave virtual por ferramenta, para a master key nunca sair do host
4. só então, o túnel ou o Tailscale
```

O LiteLLM 1.115.0 recusou subir sem master key, com ela vazia e com `sk-1234`.
Ele subiu com uma palavra de cinco letras como master key, então a força do que
você escolhe nos passos 1 e 2 é sua para conferir.

Esta stack também roda um 9Router próprio (`litellmrtk-9router`, imagem
`decolua/9router:0.6.5`, publicado em `127.0.0.1:8383`), na mesma rede Docker
dos contêineres de túnel e de tailnet. Não aponte nenhuma das opções abaixo
para ele: pela rede só o proxy precisa alcançá-lo, e o painel dele você usa em
`127.0.0.1:8383`. O que segue foi medido no 9Router 0.6.5, para a
[página Remote Access do 9RTKSync](https://github.com/pathbit/9RTKSync/blob/main/docs/wiki/Remote-Access.md);
o 9Router desta stack não foi iniciado nos testes desta página. Nessa versão as
variáveis `REQUIRE_LOGIN` e `REQUIRE_API_KEY` não mudam nada. O que o protegeu foi a senha de login dele (o valor de `INITIAL_PASSWORD` até
você gravar uma na página Profile dele, que passa a valer no lugar) e os
ajustes `Require login` e `Require API key` do próprio gateway, ligados os dois
num volume novo; com qualquer um deles desligado, um cliente que o alcançou
pôde gastar as contas dele.

## Colocando de pé: os dois perfis do compose

O LiteLLM 1.115.0 não tem recurso de túnel nem de tailnet: nenhuma rota, nada na
interface administrativa, e a imagem não traz `cloudflared` nem `tailscale`.

Este repositório declara os dois como serviços opcionais, que sobem e descem com
o resto e deixam rastro em arquivo. Nenhum dos dois perfis foi executado aqui: o
que segue descreve o que o compose declara.

```bash
# URL pública, via Cloudflare
docker compose -f docker-compose.example.yml --profile tunnel up -d

# só quem está na sua tailnet
docker compose -f docker-compose.example.yml --profile tailnet up -d
```

Sem `--profile`, nenhum dos dois sobe — o padrão continua sendo o painel preso
ao loopback.

### Antes de ligar qualquer um dos dois

Uma `LITELLM_MASTER_KEY` longa e aleatória, uma `LITELLM_UI_PASSWORD` tão
aleatória quanto ela (quem entra na UI administra o proxy inteiro) e uma chave
virtual por ferramenta, nessa ordem. O que foi medido está em
[Leia antes de ligar qualquer coisa](#leia-antes-de-ligar-qualquer-coisa).

### Cloudflare: quick tunnel ou túnel nomeado

Sem `TUNNEL_TOKEN` no `.env`, o serviço roda o `cloudflared` com
`--url http://litellmrtk-router:4000`: um **quick tunnel** apontado para o
proxy, sem configuração, cujo endereço sai no log.

```bash
docker logs litellmrtk-tunnel 2>&1 | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com'
```

Esse endereço é **novo a cada subida** e é **público para quem o tiver** — não há
lista de permissão. Serve para uma demonstração, não para o dia a dia.

Com `TUNNEL_TOKEN` preenchido (um túnel nomeado, criado no painel da Cloudflare),
o compose passa o token ao `cloudflared tunnel run`, e o destino deixa de ser o
do compose: é o que estiver configurado no túnel nomeado, na Cloudflare (visto
do contêiner do túnel, o proxy é `http://litellmrtk-router:4000`). O endereço
passa a ser estável e o túnel aceita o **Cloudflare Access na frente**, que
autentica antes de a requisição chegar no gateway e é configurado na Cloudflare,
não aqui. O token chega ao `cloudflared` pela variável de ambiente, fora da linha
de comando; esse modo não foi executado contra a Cloudflare aqui.

```bash
# .env
TUNNEL_TOKEN=<o token que o painel da Cloudflare mostra ao criar o túnel>
```

### Tailscale: a opção que não publica nada

A diferença que decide a escolha: o túnel dá um endereço que **qualquer um**
alcança; a tailnet só admite dispositivo que você cadastrou. Para um painel que
lê credenciais, a segunda é quase sempre a certa.

```bash
# 1. gere uma chave efêmera em
#    https://login.tailscale.com/admin/settings/keys
# 2. ponha no .env
TS_AUTHKEY=tskey-auth-...

# 3. suba o perfil
docker compose -f docker-compose.example.yml --profile tailnet up -d

# 4. descubra o nome na tailnet
docker exec litellmrtk-tailnet tailscale status
```

Chave **efêmera** de propósito: o nó some sozinho da sua tailnet quando o
contêiner morre, em vez de acumular máquinas fantasma na lista.

O que o perfil declara: um contêiner `litellmrtk-tailnet`, que põe o nó
`litellmrtk` na sua tailnet sem publicar o proxy nem o painel nele. O perfil não
foi executado aqui. Para ter um endereço na tailnet, use a configuração à mão da
[Opção 2](#opção-2--tailscale-o-que-preferir).

### Qual dos dois

| | Cloudflare quick | Cloudflare nomeado | Tailscale |
| :--- | :--- | :--- | :--- |
| Quem alcança | qualquer um com a URL | quem o Access deixar | só a sua tailnet |
| Endereço estável | não | sim | sim |
| Precisa de conta | não | sim (grátis) | sim (grátis) |
| Autenticação fora do produto | não | **sim** (Access) | não (mas a rede já filtra) |
| Bom para | uma demonstração | equipe, uso diário | você e os seus aparelhos |

A coluna Tailscale vale para a configuração à mão da Opção 2: o perfil
`tailnet`, como está no compose, não define endereço servido.

## Opção 1 — túnel Cloudflare (sem botão nativo aqui)

O LiteLLM 1.115.0 não tem recurso de túnel próprio: nenhuma rota, nada na
interface administrativa, e a imagem não traz o `cloudflared`. O compose de
exemplo declara o túnel como serviço opcional, o perfil `tunnel`:

```bash
docker compose -f docker-compose.example.yml --profile tunnel up -d
```

Sem `TUNNEL_TOKEN` no `.env` esse serviço roda o `cloudflared` com
`--url http://litellmrtk-router:4000`, um quick tunnel para o proxy; a seção
[Colocando de pé](#colocando-de-pé-os-dois-perfis-do-compose) tem os detalhes.
Para fazer o mesmo à mão, rode o `cloudflared` você mesmo contra a porta
publicada:

```bash
cloudflared tunnel --url http://127.0.0.1:8083
```

Ele imprime um endereço público `https://…trycloudflare.com` que alcança o
gateway sem abrir porta nenhuma no seu roteador. Nenhum túnel foi iniciado para
esta página, nem à mão nem pelo perfil: isso é o que o `cloudflared` documenta.

**Quando serve:** você precisa de uma URL alcançável de qualquer lugar,
inclusive de dispositivos que você não controla, e aceita que o endereço seja
público para quem o tiver.

**O que saber:** a URL é pública e não há lista de permissão — entre a internet
e as suas contas existem apenas a master key, as chaves virtuais e a senha da
UI. O endereço muda a cada reativação, a menos que você use um túnel nomeado
seu. E nada verifica a ordem acima por você: seja o túnel um comando ou um
perfil que você mesmo sobe, nenhuma tela vai recusar abri-lo enquanto a master
key ou a senha da UI for fraca. Defina as duas antes e a questão não se coloca.

## Opção 2 — Tailscale (o que preferir)

A sua máquina entra na sua tailnet e o gateway passa a ser alcançável num
endereço `100.x.y.z`, ou num nome MagicDNS como `http://seu-host:8083`.

**Quando serve:** quase sempre. Só os dispositivos que você cadastrou alcançam o
gateway — o endereço não é público e não há o que um estranho descubra.

**Configurando à mão.** O LiteLLM 1.115.0 não tem recurso de Tailscale, nem o
painel deste sincronizador. O perfil `tailnet` do compose de exemplo só põe um
nó na sua tailnet, sem publicar nada nela, e não foi executado aqui (veja
[Colocando de pé](#colocando-de-pé-os-dois-perfis-do-compose)), então estes
passos são os que dão um endereço:

```bash
# 1. No host que roda o gateway
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up

# 2. Descubra o endereço recebido
tailscale ip -4        # ex.: 100.101.102.103

# 3. Publique o gateway na interface da tailnet, em vez do loopback
#    (no compose, troque 127.0.0.1 pelo endereço da tailnet)
ports:
  - "100.101.102.103:8083:4000"

# 4. De outro dispositivo já na tailnet (sem a chave: 401)
curl -H "Authorization: Bearer <uma chave virtual>" http://100.101.102.103:8083/v1/models
```

Prender no endereço da tailnet em vez de `0.0.0.0` importa: `0.0.0.0` também
expõe o gateway à rede local — o Wi-Fi do café, a VLAN do escritório — que é
justamente o que se queria evitar.

## Opção 3 — proxy reverso próprio

Um VPS com Caddy ou nginx na frente, TLS terminado ali, Basic Auth ou mTLS por
cima. Dá mais trabalho, e é a única opção que permite colocar a **sua** camada
de autenticação na frente do gateway em vez de depender das chaves dele.

Compensa quando várias pessoas dividem um gateway e você quer log de acesso e
revogação por pessoa — coisas que uma master key compartilhada não oferece.

## Depois de expor, confira o que você expôs

```bash
# De outro dispositivo, SEM credencial — os dois têm de recusar
curl -si https://<seu-endereco>/v1/models | head -1     # espera-se 401
curl -si https://<seu-endereco>/key/list  | head -1     # espera-se 401

# O painel do sincronizador não deve estar exposto
curl -si -m 10 http://<seu-endereco>:9093/ | head -1    # espera-se saída vazia
```

No LiteLLM 1.115.0, depois dos quatro passos acima, os dois primeiros
responderam `401`, assim como o chat, as outras rotas de inferência e as rotas
que leem ou mudam chaves, modelos e configuração. O segundo teste pede uma rota
administrativa porque `/` respondeu `200` com a página de referência da API
nesse mesmo proxy, nem `401` nem tela de login. Nenhum dos dois testes diz se a
master key ou a senha da UI é forte: o primeiro respondeu `401` num proxy cuja
master key era uma palavra de cinco letras.

Esse proxy ainda respondeu algumas rotas a qualquer um, entre elas: a
referência da API em `/` e em `/swagger`, o documento OpenAPI dele e `/routes`
(todas as rotas que ele tem), a interface administrativa e a tela de login dela
em `/ui`, `/get/ui_settings`, `/health/liveliness`, `/health/readiness`,
`/mcp/docs`, e um conjunto de rotas `/public` e `/.well-known`. Três rotas
`POST` do proxy também responderam `200` sem chave: `/register`,
`/sso/cli/start` e `/api/event_logging/batch`. Por elas o visitante fica sabendo
que aquilo é o LiteLLM, a versão dele (`/public/model_hub/info`) e se o acesso
federado está configurado. `/public/litellm_model_cost_map` listou, entre as
entradas que já vêm nele, o identificador de upstream de cada modelo que
tínhamos cadastrado e o id interno que o proxy deu a ele. O nome que esse
modelo tem no proxy, o endereço do upstream, as chaves e as senhas não voltaram
em nenhuma das respostas.

O teste do painel usa `http://` porque o painel fala HTTP puro: por `https://`
a porta dele não completou handshake de TLS, então essa forma do teste não
distingue um painel alcançável de uma porta fechada. Alcançável, ele responde
`HTTP/1.0 401 Unauthorized`, ou `421` a um nome que não está em `ALLOWED_HOSTS`.

O painel deste sincronizador não tem motivo para sair da máquina: ele lê a API
administrativa do proxy e mostra a saúde das credenciais. Mantenha a porta dele
em `127.0.0.1`. O perfil `tunnel`, sem `TUNNEL_TOKEN`, aponta para o proxy e não
para o painel; o painel só precisa de endereço público estável para o
[acesso federado](Single-Sign-On-pt-BR.md).

Se você expuser assim mesmo, o login já está preparado: formulário próprio com
cookie de sessão, teto de dez tentativas por endereço a cada cinco minutos
(**429** com `Retry-After`), espera que dobra a cada falha e um desafio de
clique no formulário, que depois de três falhas nenhum cliente consegue deixar de
fora. O formulário, o Basic Auth dos scripts e o acesso federado têm cada um a sua janela de dez, e
cada credencial recusada deixa uma linha `[LOGIN]` no log com o endereço, nunca
com usuário ou senha.

Quando um endereço enche uma janela, aquela porta responde **429** a tudo o que
vem dele, a senha certa e a credencial de recuperação inclusive, até restarem
menos de dez tentativas dele nos últimos cinco minutos. A tentativa recusada não conta. A sessão que já
está aberta continua valendo. Atrás de um proxy reverso todo visitante chega com
o endereço do proxy: liste o proxy em `TRUSTED_PROXIES` e o painel passa a contar
o endereço que ele declara em `X-Forwarded-For`.

O proxy tem mais duas tarefas. Se termina o TLS, que envie
`X-Forwarded-Proto: https`: sem ele o cookie de sessão sai sem `Secure`, a não
ser que o acesso federado esteja ligado e o pedido chegue com o `Host` do
endereço público dele. E o painel só atende a nomes que conhece: ponha o nome
público em `ALLOWED_HOSTS`, ou ele responde **421** (endereços IP, nomes sem
ponto e o endereço público do SSO já valem).
