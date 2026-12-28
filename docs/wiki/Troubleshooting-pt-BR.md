# Solução de problemas

[English](Troubleshooting.md) | Português (Brasil) | [Español](Troubleshooting-es.md)

Sintomas concretos e o que cada um significa de fato.

---

## O contêiner fica `unhealthy` para sempre

**Com o painel desativado.** A imagem traz um `HEALTHCHECK` que sonda `/healthz`, e só o painel serve
essa rota. Com `ENABLE_WEB_DASHBOARD=0` a sonda nunca consegue ter sucesso, então o contêiner é marcado
como não saudável permanentemente, o que também impede que qualquer `depends_on: service_healthy` seja
satisfeito. Desative a verificação junto com o painel:

```yaml
healthcheck:
  disable: true
```

**Com o painel ativado.** Então o `/healthz` está respondendo `LITELLM_UNREACHABLE`: o painel está no ar
e o proxy não pôde ser lido. Veja o próximo item.

---

## `/healthz` responde `LITELLM_UNREACHABLE`

O painel está rodando e responde 503. A resposta fica em cache por até 30 s e é descartada no fim de cada
ciclo, então nunca sobrevive ao que o ciclo acabou de ler. Tem duas causas.

**O proxy respondeu, mas a leitura mais recente de `/key/list` ou `/team/list` falhou**: master key
recusada (401 ou 403), nenhuma API administrativa naquele endereço (404 ou 501), um redirecionamento, ou
um 200 sem o formato administrativo. O corpo diz `LITELLM_UNREACHABLE` nesses casos também; a causa está
no log (`master key refused` para o primeiro), e os três itens abaixo cobrem as outras mensagens. O
`/healthz` volta a 200 quando essa rota for lida corretamente de novo.

**O proxy não está respondendo `/health/liveliness` com 2xx.** Em ordem de probabilidade:

1. **Endereço errado.** Dentro do Compose, o `LITELLM_URL` tem de ser o *nome do serviço*
   (`http://litellmrtk-router:4000`), não `localhost`: `localhost` dentro do contêiner do sincronizador é o
   próprio sincronizador.
2. **O proxy ainda está subindo.** O LiteLLM roda as migrações do Prisma na primeira subida; pode levar
   mais de um minuto. O `start_period` do healthcheck dele deve permitir isso. Medido no v1.115.0, em duas
   execuções: saudável 16 a 52 s depois de subir, 0,8 a 1,0 GiB de memória em repouso (um limite de
   1,5 GiB foi suficiente).
3. **O proxy está mesmo fora do ar.**

```bash
docker exec litellmrtk-sync /opt/venv/bin/python3 -c \
  "import urllib.request;print(urllib.request.urlopen('http://litellmrtk-router:4000/health/liveliness',timeout=5).status)"
```

---

## `... answers (HTTP 404) but does not expose the LiteLLM management API`

O `LITELLM_URL` chega a um servidor que responde, mas não tem `/key/list` nem `/team/list` (`HTTP 501`
quando é um binário `litellm-gateway` rodando sozinho). Numa implantação dividida em gateway e backend,
aponte o `LITELLM_URL` para o backend, porta `4001`. Um gateway escrito só em Rust não tem essa API e não é
suportado. Veja [Variantes de gateway](Gateway-Variants-pt-BR.md).

---

## `... answers (HTTP 200), but not in the shape of the LiteLLM management API`

O endereço respondeu 200 com um corpo vazio ou com um JSON que não é uma lista de chaves nem de times, então
o ciclo falha em vez de relatar zero chaves. Confira se o `LITELLM_URL` é o endereço do próprio proxy
LiteLLM.

---

## `LITELLM_URL redirected to <Location> (HTTP <status>)`

O cliente administrativo não segue redirecionamentos, porque a master key viajaria até o destino do
redirecionamento. Defina o `LITELLM_URL` com o endereço final do proxy.

---

## Toda chave aparece como "Não declarado"

O `/key/list` devolve strings soltas em vez de objetos, a menos que seja chamado com
**`return_full_object=true`**. Sem o objeto completo não há `rpm_limit`, `tpm_limit` nem associação de time
para comparar, então nada pode ser verificado. O cliente sempre envia o parâmetro. Contra uma versão do
proxy que o ignore, a leitura falha com
`/key/list: the proxy returned <n> key(s) as identifiers only, ...` em vez de relatar zero chaves, e o
`/healthz` responde 503. Relate isso: a versão importa.

---

## O ciclo relata modelos com falha numa instalação recém-criada

O `/model/info` responde **500**, e não 200 com uma lista vazia, quando não há modelo cadastrado. Esse é um
estado normal numa instalação nova. O cliente o tolera e relata um catálogo vazio; cada seção se degrada por
conta própria, então as verificações de chave e de time continuam funcionando.

---

## Um limite incoerente é relatado e os números me parecem corretos

Leia a mensagem: ela nomeia os dois valores e qual deles vale. A surpresa mais comum é que **uma chave
*abaixo* do time dela nunca é relatada**: é um aperto deliberado. Só um valor *acima* do teto aplicável é
um achado.

A segunda mais comum: `0` é um **limite de zero**, não "sem limite". Uma chave ou um time que declare `0`
num campo de limite é relatado, porque o gateway recusa toda requisição daquela chave.

Veja [Coerência dos limites](Rate-Limit-Coherence-pt-BR.md).

---

## O `--status` sai com 1 e eu esperava 0

Esse é o contrato: o `--status` sai com `1` quando acha um limite incoerente ou um limite zero, para
funcionar como barreira de CI, e com `2` num erro operacional ou de configuração. Se você quer o relatório
sem a barreira, ignore o código de saída: `litellmrtksync --status || true`.

---

## `[ERROR] Invalid configuration: SYNC_INTERVAL='<value>' ...`

O `SYNC_INTERVAL` é zero, negativo ou não é um inteiro. O processo para na subida com saída `2`, em qualquer
modo. Defina um número inteiro de segundos maior que zero; o `--interval` segue a mesma regra.

A mesma linha com `LITELLM_MASTER_KEY contains a line break ...` quer dizer que a master key chegou com
quebra de linha, comum quando um segredo é montado a partir de um arquivo. Remova-a do valor.

---

## O painel se recusa a trocar a senha

`DASHBOARD_PASSWORD` está definida no ambiente, o que torna o ambiente a fonte da verdade. O painel diz isso
explicitamente em vez de aceitar uma troca que perderia na próxima recriação. Troque a variável e recrie o
contêiner:

```bash
docker compose -f docker-compose.example.yml up -d --force-recreate litellmrtk-sync
```

Veja [Autenticação](Authentication-pt-BR.md).

---

## Perdi a senha do painel

A **credencial de recuperação** continua válida depois que uma senha normal é definida, justamente para
isso:

```bash
docker exec litellmrtk-sync cat /app/data/.dashboard_recovery
```

Entre como `admin` com esse valor e defina uma nova senha na tela.

Se o diretório de dados foi recriado, a credencial de recuperação foi gerada de novo junto com ele; a linha
de log da subida nomeia o arquivo.

---

## A senha gravada sumiu depois de recriar o contêiner

O `DATA_DIR` está apontando para algum lugar fora do volume. Tudo o que o painel guarda (preferências, a
senha com hash, o arquivo de recuperação) vive ali. O diretório é criado na subida se não existir, o que quer
dizer que um erro de digitação produz um painel que funciona e esquece tudo no reinício, em vez de um erro.

Confira se o caminho em `DATA_DIR` é o que o volume monta.

---

## As sondas de provedor falham todas numa rede isolada

Esperado: é o proxy, não o sincronizador, que chama cada provedor para perguntar se a chave ainda é aceita,
e o proxy não tem acesso de saída. Desligue a sonda e mantenha o resto:

```yaml
- CREDENTIAL_CHECK_ENABLED=0
```

A vigilância de validade e a coerência de limites continuam funcionando; nenhuma das duas precisa da internet.

---

## Falta uma linha de log de que preciso

Confira o `LOG_LEVEL`. Uma linha `[FAILURE]` é gravada em `ERROR`; definir `LOG_LEVEL=WARNING` mantém falhas
e avisos e descarta o resto.
