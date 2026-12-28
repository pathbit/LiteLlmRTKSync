# Guia de Implantação via Docker e Docker Compose

[English](Docker-Deployment.md) | Português (Brasil)

Como rodar o **LiteLlmRTKSync** e o **LiteLLM Proxy** com Docker e Docker Compose.

## 1. Pacotes oficiais e versões de imagem

As imagens oficiais para `linux/amd64` e `linux/arm64` são publicadas no GitHub Container Registry. Use a tag numérica para fixar uma release ou `:latest` para acompanhar a versão estável mais recente. Consulte a [última release no GitHub](https://github.com/pathbit/LiteLlmRTKSync/releases/latest) para ver a tag atual. No Compose, fixe a mesma tag no campo `image`.

```bash
docker pull ghcr.io/pathbit/litellmrtksync:1.1.0
docker pull ghcr.io/pathbit/litellmrtksync:latest
docker buildx imagetools inspect ghcr.io/pathbit/litellmrtksync:1.1.0
```

O manifesto lista `linux/amd64` e `linux/arm64`. O campo `Digest` deve coincidir com o valor nas notas da release no GitHub.

Para reverter, use a tag numérica que estava em produção.

## Atualizando para a 1.2.0

A 1.2.0 passa nomes de arquivos, identificadores, rotas e ferramentas para o inglês. As rotas,
campos de formulário, parâmetros e flags antigos e o perfil `tunel` do compose continuam
funcionando. O que pode pedir uma ação sua:

- **Rode uma vez:** `docker compose -f docker-compose.example.yml up -d --remove-orphans` (com `--profile tunnel` se você usa o túnel).
  O serviço do túnel agora é `litellmrtk-tunnel`. Um túnel iniciado com o nome antigo continua
  rodando, e mantém o proxy público, até ser removido.
- **Entre de novo.** As sessões abertas terminam quando o contêiner reinicia.
- **As marcas do log mudaram.** `[FALHA]` agora é `[FAILURE]`, `[limite]` é `[limit]`,
  `[modelo · …]` é `[model · …]`, `[PAINEL]` é `[DASHBOARD]`, e os avisos trazem só o nível
  `[WARNING]` no lugar de `[AVISO]`. O `--status` imprime `[INCOHERENT]`, `[UNCAPPED  ]` e `[ERROR]`
  no lugar de `[INCOERENTE]`, `[SEM TETO  ]` e `[ERRO]`. Atualize alertas e pipelines que procurem
  as marcas antigas.
- **Ferramentas renomeadas, sem atalho:** `tools/popula_bancada` virou `tools/seed_test_bench.py`,
  `tools/registra_gateways` virou `tools/register_gateways.py`, `tools/testa_saida_de_rede` virou
  `tools/check_egress.sh` e `tools/valida_docs` virou `tools/validate_docs.py`.
- **Os objetos da bancada** agora se chamam `bench-*`, e o `seed_test_bench.py --check` conta só
  esses. O `--cleanup` remove `bench-*` e `bancada-*`: rode-o antes de popular de novo, ou o conjunto
  antigo fica ao lado do novo.

## Atualizando para a 1.1.0

O que pode pedir uma ação sua:

- **`LITELLM_UI_PASSWORD`** passa a ser obrigatória no `.env`: é a senha da interface do proxy, que antes era a `DASHBOARD_PASSWORD`.
- **Chaves de provedor** não são mais entregues ao proxy: um modelo que lê `os.environ/NOME` precisa de uma linha `- NOME` no `environment` do serviço do proxy.
- **Imagens fixadas**: o compose de exemplo usa `decolua/9router:0.6.5` e `headroom:0.46.0` em vez de `latest`. Se a sua instalação já roda uma versão mais nova, mantenha a sua tag.
- **Nome de host do painel.** Um painel acessado por um nome com ponto (`painel.exemplo.com`) precisa desse nome em `ALLOWED_HOSTS`. Endereços IP, nomes sem ponto e o endereço público do login único continuam aceitos.
- **Scripts que reaproveitam o cookie de sessão** precisam enviar `Origin` nos POSTs, e a troca de senha feita com sessão pede a senha atual. Scripts com Basic Auth não precisam de nada.
- **Login local desligado** (login único): o Basic Auth aceita somente a credencial de recuperação, não mais a senha local.
- **`/api/status`** responde `null`, e não `0`, para o que o último ciclo não conseguiu contar, e traz `lastCycleFailed`.

## 2. Implantação Rápida com Docker Run

Para executar o sincronizador apontando para um LiteLLM já existente:

```bash
docker run -d \
  --name litellmrtk-sync \
  --restart unless-stopped \
  -p 127.0.0.1:9093:9090 \
  -v litellmrtksync_data:/app/data \
  -e LITELLM_URL=http://host.docker.internal:4000 \
  -e LITELLM_MASTER_KEY=sua-master-key \
  -e DASHBOARD_USER=admin \
  -e DASHBOARD_PASSWORD=sua-senha-segura \
  ghcr.io/pathbit/litellmrtksync:latest
```

`LITELLM_URL` é o endereço que serve a API administrativa do LiteLLM: o proxy, ou o backend na
porta `4001` quando o LiteLLM está implantado em gateway e backend separados. Veja
[Variantes de gateway](Gateway-Variants-pt-BR.md).

## 3. Implantação Completa com Docker Compose

```bash
# 1. Prepare as variáveis de ambiente e preencha POSTGRES_PASSWORD, INITIAL_PASSWORD,
#    JWT_SECRET, LITELLM_MASTER_KEY, LITELLM_SALT_KEY, DASHBOARD_PASSWORD e LITELLM_UI_PASSWORD
cp .env.example .env

# 2. Crie a rede compartilhada (uma vez) e inicie a stack
docker network inspect rtk-inference-net >/dev/null 2>&1 || docker network create rtk-inference-net
docker compose -f docker-compose.example.yml up -d
```

Acesse o painel web em: **http://localhost:9093**

## 4. Headroom (opcional)

O Headroom é um proxy que compacta o que a sua ferramenta envia ao LiteLLM. Suba o perfil e aponte
a ferramenta para `http://127.0.0.1:8787/v1` com uma chave virtual do LiteLLM:

```bash
docker compose -f docker-compose.example.yml --profile headroom up -d
```

## 5. Acesso remoto

As portas ficam em `127.0.0.1`. Leia [Acesso remoto](Remote-Access-pt-BR.md) antes de ligar
qualquer um dos perfis: o túnel põe ao alcance de qualquer um a tela de login do proxy, onde uma
senha fraca entrega o proxy inteiro.

```bash
# Cloudflare: sem TUNNEL_TOKEN é um quick tunnel; `docker logs litellmrtk-tunnel` mostra o endereço.
# Com TUNNEL_TOKEN, configure o destino do túnel na Cloudflare como http://litellmrtk-router:4000
docker compose -f docker-compose.example.yml --profile tunnel up -d

# Tailscale: entra na sua tailnet com o TS_AUTHKEY e não publica nada nela
docker compose -f docker-compose.example.yml --profile tailnet up -d
```

Nenhum dos dois perfis foi executado para esta página.

## 6. Healthchecks dos contêineres

```bash
docker compose -f docker-compose.example.yml ps
```

O sincronizador expõe `/healthz` na porta 9090 (9093 no host):
- `OK` (HTTP 200): sincronizador ativo e LiteLLM legível.
- `LITELLM_UNREACHABLE` (HTTP 503): o proxy não responde, ou responde e a API
  administrativa dele não pode ser lida. Veja [Troubleshooting](Troubleshooting.md).
