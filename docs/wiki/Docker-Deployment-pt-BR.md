# Guia de implantação com Docker e Docker Compose

[English](Docker-Deployment.md) | Português (Brasil) | [Español](Docker-Deployment-es.md)

Como rodar o **LiteLlmRTKSync** e o **LiteLLM Proxy** com Docker e Docker Compose.

---

## 1. Pacotes oficiais e versões de imagem

As imagens Docker oficiais multiarquitetura (`linux/amd64` e `linux/arm64`) são publicadas no GitHub Container Registry (GHCR):

Use uma tag numérica para fixar uma release, ou `:latest` para acompanhar a release estável mais nova. A tag da release atual está na [última release no GitHub](https://github.com/pathbit/LiteLlmRTKSync/releases/latest). Para fixar no Compose, use a mesma tag numérica no campo `image`.

```bash
docker pull ghcr.io/pathbit/litellmrtksync:1.2.1
docker pull ghcr.io/pathbit/litellmrtksync:latest
docker buildx imagetools inspect ghcr.io/pathbit/litellmrtksync:1.2.1
```

O manifesto lista `linux/amd64` e `linux/arm64`. O `Digest` dele deve coincidir com o valor nas notas da release no GitHub.

Para reverter, baixe a tag numérica que estava implantada antes.

---

## Atualizando para a 1.2.1

A versão 1.2.1 atualiza as ações do GitHub que executam os testes e publicam as imagens Docker.

Se você usa a 1.2.0, mantenha a configuração e os volumes de dados. Se usa uma tag numérica,
troque-a por `1.2.1`. Depois, baixe a nova imagem e recrie o sincronizador.

---

## Atualizando para a 1.2.0

A 1.2.0 passa para o inglês os nomes de arquivos, identificadores, rotas e ferramentas. As rotas,
campos de formulário, parâmetros de consulta e flags de ferramentas antigos e o perfil `tunel` do
compose continuam funcionando. O que pode pedir uma ação sua:

- **Rode uma vez, nesta ordem:** baixe a imagem nova e depois recrie. Com o túnel, acrescente
  `--profile tunnel` ao segundo comando.

  ```bash
  docker compose -f docker-compose.example.yml pull litellmrtk-sync
  docker compose -f docker-compose.example.yml up -d --remove-orphans
  ```

  Sem o `pull`, o Compose continua rodando o `:latest` em cache, ainda a 1.1.0. Se você fixou uma
  tag numérica, troque antes para `1.2.0`. O serviço do túnel agora é `litellmrtk-tunnel`:
  `--remove-orphans` remove o que foi iniciado com o nome antigo, que de outro modo manteria o
  proxy público.
- **Entre de novo.** As sessões abertas terminam quando o contêiner reinicia.
- **As marcas do log mudaram.** `[FALHA]` agora é `[FAILURE]`, `[limite]` é `[limit]`, `[modelo · …]` é
  `[model · …]`, `[PAINEL]` é `[DASHBOARD]`, e os avisos trazem só o nível `[WARNING]` no lugar de
  `[AVISO]`. O `--status` imprime `[INCOHERENT]`, `[UNCAPPED  ]` e `[ERROR]` no lugar de
  `[INCOERENTE]`, `[SEM TETO  ]` e `[ERRO]`. Atualize alertas e pipelines que procurem as marcas
  antigas.
- **Ferramentas renomeadas, sem atalho:** `tools/popula_bancada` agora é `tools/seed_test_bench.py`,
  `tools/registra_gateways` é `tools/register_gateways.py`, `tools/testa_saida_de_rede` é
  `tools/check_egress.sh` e `tools/valida_docs` é `tools/validate_docs.py`.
- **Os objetos da bancada de testes** agora se chamam `bench-*`, e o `seed_test_bench.py --check` conta
  só esses. O `--cleanup` remove `bench-*` e `bancada-*`: rode-o antes de popular de novo, ou o conjunto
  antigo fica ao lado do novo.
- **Mensagens de log e saída dos comandos estão em inglês.** A 1.1.0 as escrevia em português: atualize
  alertas e scripts que casam com o texto.
- **Logins falhos são registrados duas vezes,** nas palavras novas e nas da 1.1.0
  (`[LOGIN] credential refused on the form, from …` e
  `[LOGIN] credencial recusada no formulário, de …`), para que filtros como o fail2ban continuem
  casando. Um filtro que casa com qualquer linha `[LOGIN]` conta cada falha duas vezes.
- **Idioma.** Instalações novas começam em inglês. Uma instalação existente em que ninguém escolheu
  idioma continua em português. A atualização é reconhecida pelos arquivos que
  a 1.1.0 deixou, que podem ser só o log: mantenha as pastas de dados e de logs, ou ela pode
  começar em inglês.

---

## Atualizando para a 1.1.0

O que pode pedir uma ação sua:

- **`LITELLM_UI_PASSWORD`** passa a ser obrigatória no `.env`: é a senha da UI do proxy, que antes era a `DASHBOARD_PASSWORD`.
- **Chaves de provedor** não são mais entregues ao proxy: um modelo que lê `os.environ/NAME` precisa de uma linha `- NAME` no `environment` do serviço do proxy.
- **Imagens fixadas**: o compose de exemplo roda `decolua/9router:0.6.5` e `headroom:0.46.0` em vez de `latest`. Se o seu já roda uma release mais nova, mantenha a sua tag.
- **Nome de host do painel.** Um painel acessado por um nome com ponto (`panel.example.com`) precisa desse nome em `ALLOWED_HOSTS`. Endereços IP, nomes sem ponto e o endereço público do login único continuam aceitos.
- **Scripts que reaproveitam um cookie de sessão** precisam enviar `Origin` nos POSTs, e uma troca de senha feita com uma sessão pede a senha atual. Scripts com Basic Auth não precisam de nada.
- **Login local desligado** (login único): o Basic Auth aceita somente a credencial de recuperação, não mais a senha local.
- **`/api/status`** responde `null`, e não `0`, para o que o último ciclo não conseguiu contar, e acrescenta `lastCycleFailed`.

---

## 2. Início rápido com Docker avulso

Se você já tem uma instância do proxy LiteLLM rodando na sua máquina ou rede:

```bash
docker run -d \
  --name litellmrtk-sync \
  --restart unless-stopped \
  -p 127.0.0.1:9093:9090 \
  -v litellmrtksync_data:/app/data \
  -e LITELLM_URL=http://host.docker.internal:4000 \
  -e LITELLM_MASTER_KEY=sk-your-master-key \
  -e DASHBOARD_USER=admin \
  -e DASHBOARD_PASSWORD=your-secure-password \
  ghcr.io/pathbit/litellmrtksync:latest
```

`LITELLM_URL` é o endereço que serve a API administrativa do LiteLLM: o proxy, ou o backend na porta
`4001` quando o LiteLLM está implantado em gateway e backend separados. Veja
[Variantes de gateway](Gateway-Variants-pt-BR.md).

---

## 3. Implantação em produção com Docker Compose

A montagem padrão de produção roda o LiteLLM (proxy de gateway), o PostgreSQL (estado e armazenamento) e o LiteLlmRTKSync (sincronizador) numa rede de gestão isolada (`litellmrtksync-net`), mais uma instância do 9Router (`litellmrtk-9router`) e a rede externa `rtk-inference-net`, que precisa existir antes do `up`.

### Passo 1: Preparar a configuração

```bash
cp .env.example .env
# Edite o .env: POSTGRES_PASSWORD, INITIAL_PASSWORD, JWT_SECRET, LITELLM_MASTER_KEY, LITELLM_SALT_KEY, DASHBOARD_PASSWORD, LITELLM_UI_PASSWORD
```

### Passo 2: Subir a stack

```bash
docker network inspect rtk-inference-net >/dev/null 2>&1 || docker network create rtk-inference-net
docker compose -f docker-compose.example.yml up -d
```

### Mapa de serviços e portas

| Serviço | Nome do contêiner | Porta interna | Porta publicada no host | Finalidade |
| :--- | :--- | :--- | :--- | :--- |
| **LiteLLM** | `litellmrtk-router` | `4000` | `127.0.0.1:8083` | Proxy de gateway compatível com a OpenAI |
| **LiteLlmRTKSync** | `litellmrtk-sync` | `9090` | `127.0.0.1:9093` | Painel do guardião e healthz |
| **PostgreSQL** | `litellmrtk-db` | `5432` | não publicada | Estado do LiteLLM |
| **9Router** | `litellmrtk-9router` | `20128` | `127.0.0.1:8383` | Gateway ao qual este proxy se encadeia |
| **Headroom** *(opcional)* | `litellmrtk-headroom` | `8787` | `127.0.0.1:8787` | Proxy de compactação de tokens |

Acesso ao painel: **http://localhost:9093**

---

## 4. Headroom (opcional)

O Headroom é um proxy que compacta o que a sua ferramenta de código envia ao LiteLLM. Suba o perfil dele
e aponte a ferramenta para `http://127.0.0.1:8787/v1` com uma chave virtual do LiteLLM:

```bash
docker compose -f docker-compose.example.yml --profile headroom up -d
```

---

## 5. Acesso remoto

As portas ficam presas em `127.0.0.1`. Leia [Acesso remoto](Remote-Access-pt-BR.md) antes de ligar
qualquer um dos perfis: o túnel põe a tela de login do proxy, onde uma senha fraca entrega o proxy
inteiro, ao alcance de qualquer um.

```bash
# Cloudflare: sem TUNNEL_TOKEN, é um quick tunnel; `docker logs litellmrtk-tunnel` mostra o endereço.
# Com TUNNEL_TOKEN, configure o destino do túnel na Cloudflare como http://litellmrtk-router:4000
docker compose -f docker-compose.example.yml --profile tunnel up -d

# Tailscale: entra na sua tailnet com o TS_AUTHKEY e não publica nada nela
docker compose -f docker-compose.example.yml --profile tailnet up -d
```

Nenhum dos dois perfis foi executado para esta página.

---

## 6. Healthchecks e monitoramento dos contêineres

Confira o status de todos os serviços:

```bash
docker compose -f docker-compose.example.yml ps
```

O sincronizador expõe `/healthz` na porta 9090 (9093 no host):
- `OK` (HTTP 200): sincronizador ativo e LiteLLM legível.
- `LITELLM_UNREACHABLE` (HTTP 503): o proxy não responde, ou responde e a API administrativa dele não
  pode ser lida. Veja [Solução de problemas](Troubleshooting-pt-BR.md).
