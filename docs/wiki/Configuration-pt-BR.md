# Configuração

[English](Configuration.md) | Português (Brasil) | [Español](Configuration-es.md)

Tudo se configura por variável de ambiente. Não há arquivo de configuração para montar nem passo
interativo de instalação: o contêiner é totalmente headless, e o painel é uma visão dessa
configuração, nunca uma segunda fonte da verdade para ela.

---

## 1. Proxy LiteLLM

| Variável | Padrão | Descrição |
| :--- | :--- | :--- |
| `LITELLM_URL` | `http://litellmrtk-router:4000` | Endereço final do processo que serve a API administrativa do LiteLLM: o proxy (dentro do Compose, o nome do serviço dele), ou o backend na porta `4001` numa implantação dividida em gateway e backend. Um redirecionamento é recusado, não seguido. Veja [Variantes de gateway](Gateway-Variants-pt-BR.md) |
| `LITELLM_MASTER_KEY` | *(vazio)* | Master key usada para ler o estado administrativo. **Obrigatória, e é um segredo**. Um valor com quebra de linha interrompe a subida com saída `2` |

A master key dá acesso administrativo de leitura completo ao proxy. Coloque-a no `.env`, nunca num
arquivo de exemplo, nunca num padrão de compose, nunca numa linha de log.

---

## 2. Ciclo de inspeção

| Variável | Padrão | Descrição |
| :--- | :--- | :--- |
| `SYNC_INTERVAL` | `300` | Segundos entre ciclos: um inteiro maior que zero. Zero, número negativo ou texto interrompem a subida com `[ERROR] Invalid configuration: SYNC_INTERVAL='<value>' ...` e saída `2`. Um ciclo para de ler depois de `SYNC_INTERVAL` segundos (nunca menos que 300), e uma resposta acima de 32 MiB é recusada |
| `REFRESH_MARGIN` | `900` | Com que antecedência uma chave virtual passa a ser relatada como vencendo |
| `CRON_ENABLED` | `1` | Agendador interno (`1`/`0`) |
| `CRON_INTERVAL` | herda `SYNC_INTERVAL` | Intervalo do agendador, quando deve ser diferente do ciclo |

`REFRESH_MARGIN` não renova nada aqui: não há o que renovar no LiteLLM. É a janela em que uma chave é
relatada como *vencendo* em vez de apenas *válida*, para que alguém tenha tempo de emitir a
substituta.

---

## 3. Teto da plataforma

| Variável | Padrão | Descrição |
| :--- | :--- | :--- |
| `PLATFORM_RPM_LIMIT` | *(vazio)* | Requisições por minuto na plataforma inteira |
| `PLATFORM_TPM_LIMIT` | *(vazio)* | Tokens por minuto na plataforma inteira |
| `PLATFORM_MAX_BUDGET` | *(vazio)* | Orçamento da plataforma inteira |

Nenhum time e nenhuma chave pode declarar acima desses. O LiteLLM aceita a configuração incoerente sem
reclamar, então é aqui que o teto é declarado. Vazio quer dizer *nenhum teto declarado*, relatado como
uma escolha, não como erro. Veja [Coerência dos limites](Rate-Limit-Coherence-pt-BR.md).

---

## 4. Painel

| Variável | Padrão | Descrição |
| :--- | :--- | :--- |
| `ENABLE_WEB_DASHBOARD` | `1` | Servir o painel (`1`/`0`) |
| `WEB_HOST` | `0.0.0.0` | Interface de escuta |
| `WEB_PORT` | `9090` | Porta HTTP dentro do contêiner |
| `ALLOWED_HOSTS` | *(vazio)* | Nomes extras pelos quais o painel atende, separados por vírgula (`*` aceita qualquer um). Endereços IP, nomes sem ponto e o endereço público do login único são sempre aceitos; qualquer outro `Host` recebe `421`. |
| `TRUSTED_PROXIES` | *(vazio)* | Proxies reversos cujo `X-Forwarded-For` é aceito, como endereços ou redes (`172.18.0.0/16`), para que o teto de tentativas conte o visitante e não o proxy. |
| `DASHBOARD_USER` | `admin` | Usuário do painel |
| `DASHBOARD_PASSWORD` | *(vazio)* | Senha do painel. Vazia quer dizer que a credencial de recuperação é usada no primeiro login |
| `DASHBOARD_RECOVERY_HASH` | automático | Credencial de emergência (usuário `admin`); gerada na primeira subida quando omitida |
| `OIDC_CLIENT_SECRET` | *(vazio)* | Segredo do cliente OIDC para a [entrada federada](Single-Sign-On-pt-BR.md). Quando definido, sobrepõe o valor gravado pela tela de configuração |
| `SSO_DISABLED` | `0` | `1` desliga o login único e traz de volta o formulário local |

`WEB_HOST=0.0.0.0` escuta dentro do contêiner. O que decide a exposição na rede é a publicação da porta:
mantenha-a em `127.0.0.1`, a não ser que tenha um motivo para o contrário.

> **Rodando com `ENABLE_WEB_DASHBOARD=0`?** A imagem traz um `HEALTHCHECK` que sonda `/healthz`, que só
> o painel serve. Com o painel desligado, essa sonda nunca consegue ter sucesso e o contêiner é relatado
> como não saudável para sempre, o que também impede que qualquer `depends_on: service_healthy` seja
> satisfeito. Desative a verificação junto com o painel:
>
> ```yaml
> healthcheck:
>   disable: true
> ```

### Quando a senha vem do ambiente

Definir `DASHBOARD_PASSWORD` torna o ambiente a fonte da verdade. O painel então **recusa** uma troca de
senha na tela e avisa, em vez de aceitá-la e perdê-la no próximo reinício. Troque no ambiente e recrie o
contêiner.

---

## 5. Validação de credenciais

| Variável | Padrão | Descrição |
| :--- | :--- | :--- |
| `CREDENTIAL_CHECK_ENABLED` | `1` | Perguntar se a credencial de cada modelo ainda é aceita, via `GET /health` no proxy, que é quem guarda a chave |
| `CREDENTIAL_CHECK_TIMEOUT` | `8` | Timeout em segundos de toda leitura da API administrativa. A chamada `GET /health` recebe `max(30, timeout × models)` |

**Custo.** Com `CREDENTIAL_CHECK_ENABLED=1`, todo ciclo chama `GET /health` no proxy, e o proxy então
envia uma chat completion real (`max_tokens` 16) por modelo cadastrado ao provedor dele. No intervalo
padrão de 300 s são 288 chamadas por modelo por dia, cobradas pelo provedor.

Desligá-la mantém a vigilância de validade e a verificação de coerência de limites rodando; só a sonda ao
vivo para. É útil quando o proxy não tem acesso de saída, caso em que toda sonda falharia por motivos que
não dizem nada sobre a chave.

---

## 6. Armazenamento e logs

| Variável | Padrão | Descrição |
| :--- | :--- | :--- |
| `DATA_DIR` | `/app/data` | Base de tudo que este contêiner escreve. **Criado na subida** |
| `LOG_DIR` | `<DATA_DIR>/logs` | Diretório de logs |
| `LOG_RETENTION_DAYS` | `30` | Dias de histórico mantidos |
| `LOG_LEVEL` | `INFO` | Nível mínimo gravado |
| `LOG_TO_STDOUT` | `1` | Escrever também no stdout (`1`/`0`) |

---

## 7. LiteLLM incluído (stacks de exemplo e de teste)

| Variável | Descrição |
| :--- | :--- |
| `POSTGRES_PASSWORD` | Senha do banco da stack incluída |
| `LITELLM_SALT_KEY` | Salt que o proxy usa para as credenciais gravadas |

As duas são obrigatórias e não têm padrão de propósito: o `docker-compose.example.yml` e o
`docker-compose.test.yml` se recusam a subir sem elas.

---

## Exemplo totalmente sem interface

Sem painel, agendador a cada minuto, logs guardados por 90 dias:

```yaml
environment:
  - LITELLM_URL=http://litellmrtk-router:4000
  - LITELLM_MASTER_KEY=${LITELLM_MASTER_KEY:?}
  - SYNC_INTERVAL=60
  - ENABLE_WEB_DASHBOARD=0
  - LOG_DIR=/app/data/logs
  - LOG_RETENTION_DAYS=90
  - LOG_TO_STDOUT=0
healthcheck:
  disable: true
```
