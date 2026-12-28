# Acesso remoto: túnel, Tailscale e o que vem antes

[English](Remote-Access.md) | Português (Brasil) | [Español](Remote-Access-es.md)

Alcançar o gateway de outra máquina (o seu notebook fora de casa, um colega de
equipe, um telefone) tem três respostas usuais. Elas diferem em quem consegue
chegar até você, e a ordem em que você liga as coisas decide se isso é seguro.

> **Esta página é sobre ENTRAR.** Fazer o tráfego SAIR por um endereço
> escolhido, para que cada conta tenha o seu próprio IP de origem, é outro problema
> com outra resposta: veja [Testar de onde o tráfego realmente sai](Egress-Testing-pt-BR.md).
> O Tailscale aparece nas duas páginas fazendo dois trabalhos sem relação.

---

## Leia antes de ligar qualquer coisa

O LiteLLM não tem flag de login de painel para ligar. O que segue foi medido no
LiteLLM 1.115.0, iniciado com as variáveis que o compose de exemplo dá a ele, a
partir de um segundo contêiner na rede do proxy:

- Sem chave, e com uma chave inválida, toda rota de inferência e toda rota
  administrativa testada respondeu `401`.
- Uma chave virtual teve chat, responses, embeddings e messages atendidos. Ela
  também leu `/model/info` (nomes dos modelos e o endereço do upstream) e `/health`,
  que fez o proxy chamar o upstream. As rotas que listam ou criam chaves,
  usuários, times, credenciais e configuração a recusaram. Limitada a um modelo,
  ela ainda passou pela rota de repasse `/mistral` do proxy: com
  `MISTRAL_API_KEY` no ambiente do proxy (o compose de exemplo não a põe
  lá), um pedido cujo corpo não citava modelo, e um `GET`, foram encaminhados
  com essa chave do provedor (o endereço do provedor foi apontado para um upstream falso
  para isso). Um corpo que citava outro modelo recebeu `403`.
- A master key foi aceita nas rotas de inferência assim como nas
  administrativas.

Uma master key que abre tudo é **segura enquanto a porta está presa em
`127.0.0.1`**, que é como todo compose daqui a publica: só a sua própria
máquina a alcança.

No momento em que você expõe o gateway, esse raciocínio se inverte. Duas coisas tornam
isso mais sério do que parece:

1. **A master key é o molho de chaves inteiro.** Ela emite chaves virtuais, lê todo
   time, orçamento e modelo, e cadastra novos. Então ela fica no host, e
   cada ferramenta recebe a sua própria chave virtual: uma chave virtual que você pode revogar é a
   diferença entre um incidente e uma rotação.
2. **A UI do próprio proxy é uma segunda entrada.** Com `UI_USERNAME` e
   `UI_PASSWORD` sem definir, o login aceitou o usuário `admin` com a
   `LITELLM_MASTER_KEY` como senha. Com as duas definidas ele recusou a master
   key, com `admin` e com o usuário configurado, e aceitou só o
   par configurado. Nos dois casos um login bem-sucedido devolveu um token que carrega uma
   chave com o papel `proxy_admin`: essa chave listou e criou chaves,
   cadastrou um modelo, mudou a configuração e teve chat atendido. Ela é emitida
   para expirar 24 horas depois do login, e um proxy reiniciado com outra
   `UI_PASSWORD` continuou aceitando-a. Então a senha da UI também administra a instalação
   inteira, e numa URL pública ela é digitada num formulário que qualquer um
   alcança. O compose de exemplo preenche as duas variáveis com `DASHBOARD_USER` e
   `LITELLM_UI_PASSWORD`, para que a senha do painel não abra o proxy.

O login conta senhas erradas. Depois de seis seguidas para um nome de usuário a partir de um
endereço, ele respondeu `429` com `Retry-After: 300` a esse nome de usuário vindo desse
endereço, a senha certa inclusive, até passarem cinco minutos. Outro
endereço continuou entrando, a master key pela API não foi afetada, e
`X-Forwarded-For` não mudou qual endereço era contado. Por um relé
que encaminhava conexões ao proxy, como faz um túnel ou um proxy reverso,
todo cliente chegou com o endereço do relé: seis senhas erradas de um
cliente deram `429` a outro cliente que mandou a certa.

A ordem, portanto, não é uma preferência:

```
1. uma LITELLM_MASTER_KEY longa e aleatória — não uma palavra escolhida por você
2. UI_USERNAME e UI_PASSWORD definidas, a senha tão aleatória quanto a master key
3. uma chave virtual por ferramenta, para a master key nunca sair do host
4. só então, o túnel ou o Tailscale
```

O LiteLLM 1.115.0 recusou subir sem master key, com ela vazia e com
`sk-1234`. Ele subiu com uma palavra de cinco letras como master key, então a força
do que você escolhe nos passos 1 e 2 é sua para conferir.

Esta stack também roda um 9Router próprio (`litellmrtk-9router`, imagem
`decolua/9router:0.6.5`, publicado em `127.0.0.1:8383`), na mesma rede Docker
dos contêineres de túnel e de tailnet. Não aponte nenhuma das opções
abaixo para ele: pela rede só o proxy precisa alcançá-lo, e o painel dele você
usa em `127.0.0.1:8383`. O que segue foi medido no 9Router 0.6.5, para
a [página de acesso remoto do 9RTKSync](https://github.com/pathbit/9RTKSync/blob/main/docs/wiki/Remote-Access-pt-BR.md);
o 9Router desta stack não foi iniciado nos testes desta página. Nessa
versão as variáveis `REQUIRE_LOGIN` e `REQUIRE_API_KEY` não mudam nada. O que
o protegeu foi a senha de login dele (o valor de `INITIAL_PASSWORD`
até você gravar uma na página Profile dele, que passa a valer no lugar) e os
ajustes `Require login` e `Require API key` dele, ligados os dois num volume novo; com
qualquer um deles desligado, um cliente que o alcançasse podia gastar as contas dele.

---

## Rodar os dois como perfis do Compose

O compose de exemplo declara o túnel e a tailnet como serviços opcionais, então eles sobem e descem
com o resto e deixam rastro num arquivo. Nenhum dos dois perfis foi executado para esta página: o que segue
descreve o que o compose declara.

```bash
docker compose -f docker-compose.example.yml --profile tunnel up -d    # URL pública pela Cloudflare
docker compose -f docker-compose.example.yml --profile tailnet up -d   # só a sua tailnet
```

Sem `--profile` nenhum dos dois sobe. Siga antes a ordem acima.

**Cloudflare.** Sem `TUNNEL_TOKEN` no `.env` o serviço roda o `cloudflared` com
`--url http://litellmrtk-router:4000`, um quick tunnel para o proxy, e o endereço está no log:

```bash
docker logs litellmrtk-tunnel 2>&1 | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com'
```

Esse endereço é novo a cada subida e público para quem o tiver: serve para uma demonstração, não para o uso
diário. Com `TUNNEL_TOKEN` (um túnel nomeado criado na Cloudflare) o compose roda
`cloudflared tunnel run`, e o destino é o configurado no túnel (do contêiner
do túnel o proxy é `http://litellmrtk-router:4000`). O endereço passa a ser estável, e você pode pôr o
Cloudflare Access na frente, configurado na Cloudflare, que autentica antes de a requisição chegar
ao gateway. Esse modo não foi executado contra a Cloudflare aqui.

**Tailscale.** Crie uma chave efêmera em <https://login.tailscale.com/admin/settings/keys>, para o
nó sair da sua tailnet quando o contêiner morrer, ponha-a no `.env` como `TS_AUTHKEY`, suba o
perfil e leia o nome do nó:

```bash
docker exec litellmrtk-tailnet tailscale status
```

O nó `litellmrtk` entra na tailnet e não publica nela nem o proxy nem o painel. Para ter
um endereço nela, use a [Opção 2](#opção-2--tailscale-a-preferida).

---

## Opção 1 — túnel Cloudflare

O LiteLLM 1.115.0 não tem recurso de túnel próprio: nenhuma rota assim, nada na interface administrativa, e nenhum
`cloudflared` na imagem. Use o [perfil do compose](#rodar-os-dois-como-perfis-do-compose) ou rode
o `cloudflared` você mesmo contra a porta publicada:

```bash
cloudflared tunnel --url http://127.0.0.1:8083
```

Ele imprime um endereço público `https://…trycloudflare.com` que alcança o seu
gateway sem abrir porta nenhuma no seu roteador. Nenhum túnel foi iniciado para esta
página, nem à mão nem pelo perfil: isso é o que o `cloudflared` documenta.

**Quando serve:** você precisa de uma URL alcançável de qualquer lugar, inclusive de dispositivos que
você não controla, e aceita que o endereço seja público para quem o tiver.

**O que saber:**

- A URL é **pública**. Não há lista de permissão: a única coisa entre a
  internet e as suas contas é a master key, as chaves virtuais e a senha da
  UI.
- O endereço muda a cada vez que o túnel é reativado, a menos que você traga o
  seu próprio túnel nomeado da Cloudflare.
- Nada confere a ordem acima por você. Seja o túnel um comando ou
  um perfil que você mesmo sobe, nenhuma tela vai se recusar a abri-lo enquanto a
  master key ou a senha da UI estiver fraca. Defina-as antes e a questão
  não se coloca.

---

## Opção 2 — Tailscale (a preferida)

A sua máquina entra na sua tailnet privada e o gateway passa a ser alcançável num
endereço `100.x.y.z`, ou num nome MagicDNS como `http://your-host:8083`.

**Quando serve:** quase sempre. Só dispositivos que você cadastrou na sua tailnet
alcançam o gateway: o endereço não é público, e não há nada para um
estranho achar.

**Configurando à mão.** O LiteLLM 1.115.0 não tem recurso de Tailscale, e tampouco o
painel deste sincronizador. O perfil `tailnet` do compose de exemplo apenas
põe um nó na sua tailnet, sem publicar nada nela, e não foi executado aqui (veja
[Rodar os dois como perfis do Compose](#rodar-os-dois-como-perfis-do-compose)), então estes
passos são os que dão um endereço:

```bash
# 1. No host que roda o gateway
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up

# 2. Descubra o endereço recebido
tailscale ip -4        # ex.: 100.101.102.103

# 3. Publique o gateway na interface da tailnet em vez do loopback
#    (no compose, troque 127.0.0.1 pelo endereço da tailnet)
ports:
  - "100.101.102.103:8083:4000"

# 4. De outro dispositivo já na tailnet (sem a chave: 401)
curl -H "Authorization: Bearer <a virtual key>" http://100.101.102.103:8083/v1/models
```

Prender no endereço da tailnet em vez de `0.0.0.0` importa: `0.0.0.0` também
expõe o gateway à rede local (o Wi-Fi do café, a VLAN do escritório), que é
exatamente o que você queria evitar.

O **MagicDNS** torna isso legível: com ele ligado, `http://your-host:8083` funciona de
qualquer dispositivo da tailnet, e o endereço sobrevive a uma troca de IP.

---

## Opção 3 — o seu próprio proxy reverso

Um VPS com Caddy ou nginx na frente, TLS terminado ali, Basic Auth ou mTLS por
cima. Dá mais trabalho, e é a única opção que permite pôr a sua própria camada de
autenticação na frente do gateway em vez de depender das chaves dele.

Vale a pena quando várias pessoas dividem um gateway e você quer log de acesso e
revogação por pessoa, coisas que uma master key compartilhada não oferece.

---

## Qual escolher

| | Túnel | Tailscale | Proxy reverso |
| :--- | :--- | :--- | :--- |
| Quem alcança | qualquer um com a URL | só a sua tailnet | quem você deixar passar |
| Configuração | um comando | 3 comandos | trabalho de verdade |
| Endereço estável | não (a menos que nomeado) | sim (MagicDNS) | sim |
| No compose de exemplo | perfil `tunnel` | perfil `tailnet` (não publica nada) | — |
| Padrão sensato | para uma demonstração pontual | **para o uso diário** | montagens compartilhadas ou auditadas |

---

## Depois de expor, confira o que você expôs

```bash
# De outro dispositivo, SEM credenciais — os dois devem recusar
curl -si https://<your-address>/v1/models | head -1     # espera-se 401
curl -si https://<your-address>/key/list  | head -1     # espera-se 401

# O painel do sincronizador não deve estar exposto de forma alguma
curl -si -m 10 http://<your-address>:9093/ | head -1    # espera-se nenhuma saída
```

No LiteLLM 1.115.0, depois dos quatro passos acima, os dois primeiros responderam `401`,
e o mesmo fizeram o chat, as outras rotas de inferência e as rotas que leem ou mudam
chaves, modelos e configuração. A segunda verificação pede uma rota administrativa
porque `/` respondeu `200` com a página de referência da API nesse mesmo proxy,
nem `401` nem uma tela de login. Nenhuma das verificações diz se a master key ou
a senha da UI é forte: a primeira respondeu `401` num proxy cuja master key
era uma palavra de cinco letras.

Esse proxy ainda respondeu algumas rotas a qualquer um, entre elas: a referência da API
em `/` e `/swagger`, o documento OpenAPI dele e `/routes` (todas as rotas que ele tem),
a interface administrativa e a tela de login dela em `/ui`, `/get/ui_settings`,
`/health/liveliness`, `/health/readiness`, `/mcp/docs`, e um conjunto de rotas `/public`
e `/.well-known`. Três rotas `POST` do proxy também responderam `200`
sem chave: `/register`, `/sso/cli/start` e
`/api/event_logging/batch`. Por elas o visitante fica sabendo que aquilo é o LiteLLM, a
versão dele (`/public/model_hub/info`) e se o login único está configurado.
`/public/litellm_model_cost_map` listou, entre as entradas que já vêm nele, o
identificador de upstream de cada modelo que tínhamos cadastrado e o id interno que o
proxy deu a ele. O nome que esse modelo tem no proxy, o endereço do upstream, as
chaves e as senhas não voltaram em nenhuma das respostas.

A verificação do painel usa `http://` porque o painel fala HTTP puro: por
`https://` a porta dele não completou nenhum handshake de TLS, então essa forma da verificação não
distingue um painel alcançável de uma porta fechada. Alcançável, ele responde
`HTTP/1.0 401 Unauthorized`, ou `421` a um nome que não está em `ALLOWED_HOSTS`.

O painel deste sincronizador não tem motivo para sair da máquina: ele lê a
API administrativa do proxy e mostra a saúde das credenciais. Mantenha a porta dele em
`127.0.0.1`. O perfil `tunnel`, sem `TUNNEL_TOKEN`, aponta para o proxy
e não para o painel; o painel só precisa de um endereço público estável para a
[entrada federada](Single-Sign-On-pt-BR.md).

Se você o expuser assim mesmo, o login está preparado para isso: formulário próprio com um
cookie de sessão, teto de dez tentativas por endereço a cada cinco minutos
(**429** com `Retry-After`), uma espera que dobra a cada falha e um desafio de
clique no formulário, que depois de três falhas nenhum cliente consegue deixar de fora. O
formulário, o Basic Auth que os scripts usam e o login único têm cada um a sua própria janela de dez. Cada
credencial recusada deixa uma linha `[LOGIN]` no log com o endereço, nunca o
usuário nem a senha.

Depois que um endereço enche uma janela, aquela porta responde **429** a tudo o que
vem dele, a senha certa e a credencial de recuperação inclusive, até que
menos de dez das tentativas dele tenham menos de cinco minutos. Uma tentativa recusada não conta. Uma sessão
que já está aberta continua funcionando. Atrás de um proxy reverso todo visitante chega
com o endereço do proxy: liste o proxy em `TRUSTED_PROXIES` e o painel
passa a contar o endereço que o proxy declara em `X-Forwarded-For`.

Um proxy tem mais duas tarefas. Se ele termina o TLS, faça-o enviar
`X-Forwarded-Proto: https`: sem isso o cookie de sessão sai sem
`Secure`, a não ser que o login único esteja ligado e a requisição chegue com o `Host`
do endereço público dele. E o painel só atende a nomes que conhece: ponha o
nome público em `ALLOWED_HOSTS`, ou ele responde **421** (endereços IP, nomes
sem ponto e o endereço público do login único já são aceitos).
