# Instalação

[English](Installation.md) | Português (Brasil) | [Español](Installation-es.md)

Dois caminhos suportados: Docker Compose ao lado do seu proxy LiteLLM, ou um ambiente virtual local
para desenvolvimento. Os dois precisam das mesmas duas coisas: o endereço do proxy e a master key dele.
Numa implantação do LiteLLM dividida em gateway e backend, o endereço é o do backend, porta `4001`;
[Variantes de gateway](Gateway-Variants-pt-BR.md) lista o que funciona e o que não funciona.
Para um guia completo com Docker run, Compose, Headroom, Tunnel e Tailscale, veja o [Guia de implantação com Docker e Docker Compose](Docker-Deployment-pt-BR.md).

---

## Início rápido

- Para implantar com Docker, instale o [Docker com Compose](https://docs.docker.com/compose/install/). As imagens oficiais suportam `linux/amd64` e `linux/arm64`.
- Ao conectar a um gateway existente, tenha o [LiteLLM Proxy](https://docs.litellm.ai/docs/proxy/quick_start) rodando e acessível ao sincronizador.
- Para desenvolvimento local, instale o [Python 3.10 ou mais recente](https://www.python.org/downloads/) e use um ambiente virtual. Instale o [Git](https://git-scm.com/downloads) para clonar o repositório.
- Para as ferramentas opcionais de agente, instale o [Node.js 24 LTS ou mais recente](https://nodejs.org/en/download) e siga o [início rápido das ferramentas de agente](https://github.com/pathbit/LiteLlmRTKSync/blob/main/docs/agent-tools.pt-BR.md).

1. Clone o repositório com `git clone https://github.com/pathbit/LiteLlmRTKSync.git`.
2. Na raiz do repositório, copie o [`.env.example`](https://github.com/pathbit/LiteLlmRTKSync/blob/main/.env.example) para `.env` e preencha `POSTGRES_PASSWORD`, `INITIAL_PASSWORD`, `JWT_SECRET`, `LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`, `DASHBOARD_PASSWORD` e `LITELLM_UI_PASSWORD` (a senha da UI do próprio proxy). Entre no painel com o usuário e a senha definidos no `.env`.
3. Confira a rede compartilhada com `docker network inspect rtk-inference-net`. Se ela não existir, crie-a uma vez com `docker network create rtk-inference-net`.
4. Valide a configuração e suba os serviços com o [arquivo Compose versionado](https://github.com/pathbit/LiteLlmRTKSync/blob/main/docker-compose.example.yml).

```bash
docker compose --env-file .env -f docker-compose.example.yml config --quiet
docker compose --env-file .env -f docker-compose.example.yml up -d
```

O primeiro comando deve terminar com sucesso. Depois da subida, abra o painel em `http://127.0.0.1:9093`. O endpoint `/healthz` deve devolver HTTP 200 assim que o LiteLLM Proxy estiver pronto e acessível ao sincronizador.

## Docker Compose

O sincronizador guarda o estado no volume de dados dele e nunca toca no Postgres do proxy: ele
conversa com a API administrativa. Copie o serviço `litellmrtk-sync` do
[`docker-compose.example.yml`](https://github.com/pathbit/LiteLlmRTKSync/blob/main/docker-compose.example.yml)
para o lado do seu proxy, ou rode esse arquivo como está: nele o proxy é o `litellmrtk-router`, com o
banco `litellmrtk-db`.

Se você copiar o serviço para o lado do seu próprio proxy, mantenha `condition: service_healthy` (o
LiteLLM roda as migrações dele na subida, e o proxy precisa de um `healthcheck` próprio), o `:?` nos
segredos e uma rede nomeada própria, para que duas stacks no mesmo daemon não resolvam os nomes curtos
uma da outra.

### Rodando a stack de teste incluída

O repositório traz uma stack completa (Postgres, um proxy LiteLLM de verdade e o sincronizador):

```bash
cp .env.example .env    # preencha POSTGRES_PASSWORD, LITELLM_MASTER_KEY, LITELLM_SALT_KEY, DASHBOARD_PASSWORD, LITELLM_UI_PASSWORD
docker compose -f docker-compose.test.yml up -d
```

Tudo fica preso ao loopback, e o nome do projeto e o da rede são próprios
(`litellmrtksync-test`, `litellmrtksync-test-net`), então os nomes nunca colidem com uma stack que você
já tenha rodando, nem com o `docker-compose.example.yml`, cujos serviços respondem exatamente pelos
mesmos nomes de host. As portas no host são as mesmas nos dois arquivos (`8083` e `9093`), então as duas
stacks não podem estar no ar ao mesmo tempo.

Os contêineres desta stack têm nomes diferentes dos do exemplo de propósito:
`litellmrtk-test-db`, `litellmrtk-test-router` e `litellmrtk-test-sync`. Todo `docker exec` no resto
desta wiki cita `litellmrtk-sync`, o contêiner da stack de exemplo; contra esta, use
`litellmrtk-test-sync`.

---

## Ambiente virtual local

Instale o [Python 3.10 ou mais recente](https://www.python.org/downloads/) e o [Git](https://git-scm.com/downloads) para baixar o código.
O CI testa automaticamente as duas versões menores estáveis mais recentes do Python ainda com suporte.
A imagem Docker publicada usa a mais antiga das duas. Ao criar a imagem localmente, o padrão é Python 3.14.

### 1. Clonar

```bash
git clone https://github.com/pathbit/LiteLlmRTKSync.git
cd LiteLlmRTKSync
```

### 2. Criar e ativar

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e .
```

### 3. Configurar

```bash
cp .env.example .env
```

O `.env` é ignorado pelo git e precisa continuar assim. O arquivo de exemplo não traz valor secreto
nenhum, de propósito; veja [Configuração](Configuration-pt-BR.md) para todas as variáveis.

A linha de comando não lê o `.env`: quem lê é o Compose. Para os comandos abaixo, exporte as variáveis
no seu shell (`LITELLM_URL`, `LITELLM_MASTER_KEY`) ou passe `--url`, e aponte `DATA_DIR` para um diretório
com permissão de escrita; quando `/app/data` não pode ser criado, o arquivo de recuperação e o log são
gravados no seu diretório pessoal.

### 4. Rodar

```bash
# Inspecionar uma vez: chaves, contagens e achados de limite
litellmrtksync --status --url http://127.0.0.1:8083

# Uma passada só
DATA_DIR=./data litellmrtksync --once

# Daemon com o painel
DATA_DIR=./data litellmrtksync --daemon
```

| Código de saída | `--status` | `--once` |
| :--- | :--- | :--- |
| `0` | Os limites são coerentes | Chaves, times e modelos foram lidos |
| `1` | Um limite é incoerente, ou é zero | Uma leitura falhou, ou o ciclo foi interrompido |
| `2` | Erro operacional ou de configuração | Configuração inválida |

`litellmrtksync`, `litellm-rtksync`, `LiteLlmRTKSync` e `LiteLLMRTKSync` são instalados como pontos de
entrada; são o mesmo comando.

---

## Primeiro acesso ao painel

**Não há senha de fábrica.** Na primeira subida, se `DASHBOARD_PASSWORD` está vazia, uma credencial de
recuperação é gerada e gravada com modo `0600` dentro do diretório de dados. O log nomeia o arquivo,
nunca o valor. Entre com ela e depois defina a sua própria senha na tela.

Veja [Autenticação](Authentication-pt-BR.md) para o fluxo completo, inclusive o modo headless.

---

## Verificando que funciona

```bash
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9093/healthz   # 200 = OK
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9093/          # 401 sem autenticação
```

O `/healthz` não exige autenticação de propósito (é a sonda de saúde do contêiner) e responde `OK` ou
`LITELLM_UNREACHABLE`. Nenhuma rota serve dados do proxy sem sessão ou Basic Auth.

---

## Atualização

```bash
docker compose --env-file .env -f docker-compose.example.yml pull litellmrtk-sync
docker compose --env-file .env -f docker-compose.example.yml up -d --remove-orphans
```

O `pull` vem primeiro: sem ele, o Compose continua rodando o `:latest` em cache. Com o túnel,
acrescente `--profile tunnel` ao segundo comando. Vindo da 1.1.0, leia também
[Atualizando para a 1.2.0](Docker-Deployment-pt-BR.md#atualizando-para-a-120).
