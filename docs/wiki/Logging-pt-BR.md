# Logs

[English](Logging.md) | Português (Brasil) | [Español](Logging-es.md)

O stdout do contêiner é volátil: some no `docker rm`, é truncado pelo driver de log e não sobrevive a
um reinício. Os eventos que importam (ciclos que falharam, chaves encontradas expiradas, limites
incoerentes, acesso ao painel) são por isso também gravados num arquivo, com rotação diária e expurgo
por idade.

Implementado em [`src/litellm_rtksync/logs.py`](https://github.com/pathbit/LiteLlmRTKSync/blob/main/src/litellm_rtksync/logs.py).

---

## Configuração

| Variável | Padrão | Descrição |
| :--- | :--- | :--- |
| `LOG_DIR` | `<DATA_DIR>/logs` | Diretório de destino. Recorre a `~/.litellmrtksync/logs` quando o diretório de dados não aceita escrita; quando `DATA_DIR` não pode ser criado, a base passa a ser o diretório pessoal e o log vai para `~/logs` |
| `LOG_RETENTION_DAYS` | `30` | Dias que um arquivo rotacionado é mantido. Mínimo `1`; um valor impossível de interpretar cai para 30 |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `LOG_TO_STDOUT` | `1` | `0` para de espelhar no stdout. O arquivo continua recebendo tudo |

---

## Rotação e retenção

- Um arquivo, `litellmrtksync.log`, rotacionado à **meia-noite UTC**.
- Os arquivos rotacionados se chamam `litellmrtksync.log.YYYY-MM-DD`.
- `backupCount` é igual a `LOG_RETENTION_DAYS`, então a rotação diária mantém exatamente essa quantidade
  de dias.
- A cada subida, `purge_expired_logs()` também apaga arquivos rotacionados mais antigos que a janela de
  retenção. Isso pega arquivos deixados por um contêiner que ficou parado por um tempo, que o
  `backupCount` sozinho nunca revisita.

---

## Níveis e marcas

As linhas trazem uma marca: `CRON`, `FAILURE`, `limit`, `AUTH`, `LOGIN`, `SSO`, `LOG`, `DASHBOARD` e
`model · <name>`. Uma linha `FAILURE` é gravada em `ERROR`; uma linha cuja marca só repetiria o nível
(`INFO`, `WARNING`, `ERROR`) não tem marca. Assim, `LOG_LEVEL=WARNING` mantém falhas e avisos.

Um login falho grava duas linhas `[LOGIN]`, em inglês e nas palavras em português da 1.1.0, para que
filtros escritos para a 1.1.0 continuem casando.

---

## O que nunca chega ao log

- A **master key** do proxy.
- Uma **chave virtual** inteira: uma chave sem apelido é identificada pelos seis últimos caracteres do
  token.
- A **senha do painel** ou o valor da credencial de recuperação. A linha de subida nomeia o *arquivo* que
  a guarda, nunca o conteúdo:

```
[AUTH] Recovery credential generated for user 'admin'. Read it with: docker exec <container> cat /app/data/.dashboard_recovery  (or set your own with DASHBOARD_RECOVERY_HASH)
```

Linhas de log são enviadas a agregadores, coladas em tickets e lidas por pessoas que não deveriam ter a
credencial. Uma credencial numa linha de log é uma credencial publicada.

---

## Como ler

```bash
# Acompanhar a saída do contêiner
docker logs -f litellmrtk-sync

# O arquivo persistente
docker exec litellmrtk-sync cat /app/data/logs/litellmrtksync.log

# Só os achados
docker exec litellmrtk-sync grep -E "\[ERROR\]|\[WARNING\]" /app/data/logs/litellmrtksync.log
```

---

## Fora do versionamento

Logs não são commitados, nem nada mais que o contêiner escreve. O `.gitignore` cobre `logs/`, `tmp/`,
`*.sqlite*`, `.env` e o arquivo de recuperação. Um log carrega detalhe operacional de uma instalação real
e pertence ao volume, nunca ao repositório.
