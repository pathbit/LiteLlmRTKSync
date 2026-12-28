# Licenciamento e capacidade

[English](Licensing-And-Capacity.md) | Português (Brasil) | [Español](Licensing-And-Capacity-es.md)

"Somos doze devs, quantas licenças eu compro?" é a pergunta com que todo mundo
chega, e neste repositório ela tem **a forma errada**.

Os irmãos multiplexam assinaturas de consumo: para eles uma licença é uma conta,
com titular, e a contagem é a resposta. O LiteLLM multiplexa **chaves virtuais
emitidas sobre uma credencial de API que já é sua**. Ninguém compra "mais uma
licença" aqui. Você reparte um teto que já comprou e sobe de tier quando ele
aperta. O que se dimensiona não é número de pessoas: é `rpm_limit`, `tpm_limit` e
um orçamento, arranjados numa cadeia que esta ferramenta existe para conferir:

```
Σ (chaves de um time)  ≤  teto do time  ≤  PLATFORM_*  ≤  o tier de API do provedor
```

O elo de baixo é o que [Coerência dos limites](Rate-Limit-Coherence-pt-BR.md) verifica
e denuncia. O elo de cima é **publicado**, então, ao contrário do caminho de
assinatura, este fecha com números reais. Esta página é como ir do número de
pessoas até esses números, e de volta ao painel que diz se você acertou.

---

## O que é publicado e o que não é

**Assinaturas de consumo não publicam capacidade absoluta.** A Anthropic publica
uma janela e um multiplicador (*"Your session-based usage limit will reset every
five hours"*, *"Max 5x provides five times more usage per session than the Pro
plan"*) e nunca um número
`[FONTE: https://support.claude.com/en/articles/11049741-what-is-the-max-plan — lido em 12/09/2026]`.
A página de limites dela diz que o consumo depende de *"the length and complexity of
your conversations, the features you use, which Claude model you're chatting with,
and the effort level you've selected"*
`[FONTE: https://support.claude.com/en/articles/11647753-how-do-usage-and-length-limits-work — lido em 12/09/2026]`.
É por isso que uma tabela "1 licença = 4 devs" não pode ser escrita com
honestidade por ninguém, aqui ou nas wikis irmãs.

**O caminho de API é a exceção, e é o caminho deste projeto**
`[FONTE: https://platform.claude.com/docs/en/api/rate-limits — lido em 12/09/2026]`:

| Tier | RPM (Opus 5 / Sonnet 5) | ITPM | OTPM | Teto de gasto mensal |
| :--- | ---: | ---: | ---: | ---: |
| Start | 1.000 | 2.000.000 | 400.000 | US$ 500 |
| Build | 5.000 | 5.000.000 | 1.000.000 | US$ 1.000 |
| Scale | 10.000 | 10.000.000 | 2.000.000 | US$ 200.000 |

Duas ressalvas da mesma página importam para um time que entra todo no mesmo dia:
organizações novas podem começar no **Evaluation tier, com limites abaixo dos
limites padrão** mostrados lá, e um salto brusco de uso aciona **acceleration
limits** (429). O tier escolhido abaixo é o de regime, não o do primeiro dia.

**Essa tabela é da Anthropic, e o LiteLLM é multiprovedor de propósito**: cada
entrada de `/model/info` carrega o seu `provider`
`[FONTE: src/litellm_rtksync/models.py, RegisteredModelRecord.provider]`. Para cada outro provedor do seu
catálogo, o topo da cadeia é a página de rate limits *daquele* provedor, que você
precisa ler e citar com URL e data, como esta página cita a da Anthropic. Não
presuma simetria entre fornecedores: aqui só a da Anthropic foi lida.

## A regra que muda a conta

Citando exatamente a mesma página: *"For most Claude models, only uncached input
tokens count toward your ITPM rate limits."* `input_tokens` conta,
`cache_creation_input_tokens` conta, `cache_read_input_tokens` **não conta**. No
histórico medido abaixo, **98,2% de todos os tokens trafegados são leitura de
cache**, e a razão entre a mediana da entrada total e a mediana da entrada que
conta é **23,6×**, neste corpus, neste instante; a razão se move com a carga de
trabalho, então meça a sua. Quem dimensiona o caminho deste gateway somando os
tokens totais compra algo como vinte vezes o tier de que precisa.

A regra é da página de rate limits da **API**, que é exatamente onde o LiteLLM
está, então aqui a demanda é medida em entrada não cacheada. Os medidores de
assinatura dos gateways irmãos não prometem nada disso, e por isso as páginas
deles usam tokens totais.

## A demanda, medida

`[FONTE: tools/measure_agent_usage.py sobre ~/.claude/projects/**/*.jsonl, uma
máquina, instantâneo tirado em 2026-09-13T02:11:02Z]`

**Leia o bloco abaixo como um instantâneo, não como uma constante.** O corpus é o
histórico do Claude Code de um operador só, e ele cresce a cada sessão: rodar o
script de novo na mesma máquina dá outros números; deu um resultado diferente em
cada rodada feita enquanto esta página era reescrita. Por isso os valores aqui
estão datados ao segundo e presos a uma máquina, e **o único perfil que deve
dimensionar a sua cadeia é o que você obtiver rodando o script**. O que se
reproduz entre máquinas é o método; os valores nunca iriam se reproduzir.

Esta é a saída completa do script naquele instante: todas as linhas que ele
imprime, nenhuma editada:

```
== full history (no session filter) ==
type=assistant lines with usage             : 36200
distinct message.id                         : 16698
inflation factor from counting lines        : 2.17x

== sample (sessions with >= 10 turns and >= 300s active) ==
sessions analyzed                           : 134
unique turns (dedup by message.id)          : 7441
T_in  input counted for ITPM     median     : 3745
T_in  input counted for ITPM     p90        : 7668
T_out output                     median     : 732
T_out output                     p90        : 1351
T_cache cache read               median     : 83413
T_tot total input (counted+cache) median    : 88353
T_tot total input (counted+cache) p90       : 205437
R_h   requests per active hour   median     : 213
R_h   requests per active hour   p90        : 342
cache read share of total                   : 98.2%
total input / counted input ratio           : 23.6x
peak concurrent sessions                    : 13
```

**Os dois cabeçalhos são dois universos diferentes, e misturá-los é o erro mais
fácil de cometer aqui.** O `full history` percorre todas as linhas do histórico, sem
filtro. O `sample` só fica com sessões de pelo menos 10 turnos e 300 segundos
ativos, porque uma sessão de três mensagens não diz nada sobre ritmo, e é ritmo o
que o resto do bloco mede. Por isso os 7.441 turnos da amostra e os 16.698 ids
distintos do histórico **não** são a mesma grandeza: o filtro é
`MIN_TURNS_PER_SESSION` e `MIN_ACTIVE_SECONDS`, e o script o imprime no cabeçalho.

Três ressalvas viajam com esses números, e nenhuma delas é enfeite:

1. **A deduplicação não é opcional.** Uma resposta da API é gravada em várias
   linhas `type: "assistant"` (o texto mais cada bloco de ferramenta), repetindo o
   mesmo `message.id` e o mesmo `usage`. Contar linhas infla tudo em **2,17×**:
   `36.200 linhas contra 16.698 ids distintos`, as três linhas sob `full history`
   acima, impressas pelo mesmo script na mesma rodada. Qualquer número de consumo
   tirado do JSONL do Claude Code sem deduplicar por `message.id` está errado por
   um fator dois.
2. **23,6× é a razão entre duas medianas**, não a mediana das razões: uma ordem de
   grandeza, não contabilidade.
3. **A máquina medida roda orquestração com subagentes.** Leia
   `R_h ≈ 213 req/h` como *uma sessão de agente* (uma requisição a cada ~17 s), não
   como *um dev digitando*. O uso interativo da CLI sem subagentes mede menos. Rode
   o script na sua máquina antes de confiar na tabela abaixo.

## Dimensionando a cadeia — a tabela que fecha

`[FONTE: tools/sizing.py, rodado em 13/09/2026, com o perfil medido acima e a
tabela publicada de tiers]`

`c` é o fator de concorrência: a fração do time requisitando no mesmo momento.
**`c` e a folga `F` são escolhidos, não medidos.** Os 0,4 / 0,6 / 1,0 e os 30%
abaixo foram escolhidos, e variam entre as linhas de propósito, para mostrar o
quanto deslocam a resposta; o `tools/sizing.py` é o lugar onde esses dois números
foram *escolhidos*, então citá-lo como fonte deles seria circular. Meça o seu `c`
no log de gasto, do jeito que a seção do painel abaixo descreve, e troque-os. A
conta é por minuto, porque um teto por minuto estoura antes de um teto por janela:

```
RPM_exigido  = N × c × R_h / 60 × (1 + F)
ITPM_exigido = RPM_exigido × T_in        (entrada não cacheada — veja a regra acima)
OTPM_exigido = RPM_exigido × T_out
```

**Perfil mediano** (`R_h`=213, `T_in`=3.745, `T_out`=732), folga `F` = 30%:

| devs | c | sessões | RPM | ITPM | OTPM | menor tier |
| ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| 3 | 0,4 | 1,2 | 6 | 20.740 | 4.054 | Start |
| 3 | 0,6 | 1,8 | 8 | 31.110 | 6.081 | Start |
| 3 | 1,0 | 3,0 | 14 | 51.850 | 10.135 | Start |
| 12 | 0,4 | 4,8 | 22 | 82.959 | 16.215 | Start |
| 12 | 0,6 | 7,2 | 33 | 124.439 | 24.323 | Start |
| 12 | 1,0 | 12,0 | 55 | 207.398 | 40.538 | Start |
| 40 | 0,4 | 16,0 | 74 | 276.531 | 54.051 | Start |
| 40 | 0,6 | 24,0 | 111 | 414.796 | 81.076 | Start |
| 40 | 1,0 | 40,0 | 185 | 691.327 | 135.127 | Start |

**Perfil p90** (`R_h`=342, `T_in`=7.668, `T_out`=1.351), mesma folga:

| devs | c | sessões | RPM | ITPM | OTPM | menor tier |
| ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| 3 | 0,4 | 1,2 | 9 | 68.184 | 12.013 | Start |
| 3 | 0,6 | 1,8 | 13 | 102.276 | 18.020 | Start |
| 3 | 1,0 | 3,0 | 22 | 170.460 | 30.033 | Start |
| 12 | 0,4 | 4,8 | 36 | 272.735 | 48.052 | Start |
| 12 | 0,6 | 7,2 | 53 | 409.103 | 72.079 | Start |
| 12 | 1,0 | 12,0 | 89 | 681.839 | 120.131 | Start |
| 40 | 0,4 | 16,0 | 119 | 909.118 | 160.175 | Start |
| 40 | 0,6 | 24,0 | 178 | 1.363.677 | 240.262 | Start |
| 40 | 1,0 | 40,0 | 296 | 2.272.795 | 400.436 | **Build** |

As duas tabelas são a saída inteira do script: nove linhas por perfil, nada
recortado.

Três leituras:

- **Quarenta devs no perfil mediano ainda cabem no Start.** Só o canto extremo
  (quarenta devs, todos simultâneos, no perfil p90) pede Build, e quem empurra é o
  **ITPM** (2,27 M contra 2,00 M), com o **OTPM** cruzando por um fio logo atrás
  (400.436 contra 400.000). O RPM não chega perto: 296 contra 1.000.
- **O teto de rajada raramente é o que dói.** Com `c` = 0,6 no perfil mediano, os
  1.000 RPM do Start cobrem 120× a demanda de três devs, 30× a de doze e 9× a de
  quarenta.
- **`c` e `N` entram na fórmula do mesmo jeito**: `U_sim` é o produto dos dois,
  então dobrar qualquer um dobra a demanda. O que faz valer a pena medir `c` não é
  uma alavancagem extra na conta; é que você já sabe `N` exatamente e está chutando
  `c`. Quarenta devs a `c` = 0,4 e doze a `c` = 1,0 caem no mesmo tier, o que é um
  fato sobre o chute, não sobre a fórmula.

## Da tabela para o `PLATFORM_*`

É o ponto desta página. O tier escolhido é o topo da cadeia, e o LiteLLM não tem
campo para ele, então ele vem do ambiente
`[FONTE: src/litellm_rtksync/config.py, Settings.from_env]`:

```bash
PLATFORM_RPM_LIMIT=1000
PLATFORM_TPM_LIMIT=2000000
PLATFORM_MAX_BUDGET=500
```

**Mas confira a unidade antes de copiar o número.** O ITPM do provedor conta
*entrada* não cacheada; o `tpm_limit` do LiteLLM conta outra coisa, e qual depende
do proxy que você roda. Verificado lendo o upstream do LiteLLM vendorizado em
`tmp/litellm`, commit `2618071`, que declara a versão **1.102.0** em
`pyproject.toml:3`, lido em 12/09/2026. Os números de linha abaixo são daquela
árvore, e resolvem upstream em `https://github.com/BerriAI/litellm/blob/2618071/`:

- O limitador padrão é o **v3**: o registro de hooks liga
  `parallel_request_limiter` ao handler v3
  `[FONTE: litellm/proxy/hooks/__init__.py:21]`. O tipo de limite dele é por padrão
  `total` `[FONTE: litellm/proxy/hooks/parallel_request_limiter_v3.py:4002]`, e
  para `input` e `total` ele **subtrai os tokens cacheados** (*"providers like AWS
  Bedrock don't count cached tokens toward rate limits"*)
  `[FONTE: mesmo arquivo, linhas 3715-3761]`. Ou seja, `tpm_limit` ≈ entrada não
  cacheada **mais saída**: no perfil medido são 4.477 tokens por requisição contra
  os 3.745 que o ITPM do provedor conta, e pôr o ITPM do tier em
  `PLATFORM_TPM_LIMIT` é conservador em cerca de **20%**; o `tools/sizing.py`
  imprime essa comparação para os dois perfis. Aceitável.
- O limitador **legado** conta `usage.total_tokens` inteiro, com a leitura de cache
  dentro `[FONTE: litellm/proxy/hooks/parallel_request_limiter.py:37-41]`. Ele só
  volta quando `LEGACY_MULTI_INSTANCE_RATE_LIMITING` é verdadeira
  `[FONTE: litellm/proxy/hooks/__init__.py:31]`. Nesse caminho `tpm_limit` e ITPM
  diferem pelos **23,6×** inteiros da razão de cache, e um `PLATFORM_TPM_LIMIT`
  copiado direto do tier estrangula você em cerca de 4% do que foi pago.

Confira qual dos dois o seu proxy roda antes de copiar o número: a sua versão do
LiteLLM e essa flag, na sua própria implantação.

Depois reparta para baixo (tetos de time abaixo da plataforma, tetos de chave
abaixo do time) e use `--status` como barreira:

```bash
litellmrtksync --status --url http://127.0.0.1:8083
```

**Declarar `PLATFORM_*` acima do seu tier é escrever ficção no ambiente**: o mesmo
erro que este projeto existe para pegar, um nível acima. Uma chave que declara 600
sob um time com teto de 60 recebe 60; uma plataforma que declara 5.000 RPM sobre
um tier Start recebe 1.000, e nos dois casos o cadastro diz outra coisa e nada
reclama. Os quatro campos comparados estão em `CAP_FIELDS`
`[FONTE: src/litellm_rtksync/gateway.py]`.

Deixar `PLATFORM_*` vazio é uma **escolha, não um erro**: o `--status` lista uma
chave sem nada acima como `[UNCAPPED  ]` e segue comparando chave contra time. Mas
um nível de plataforma vazio significa que o dimensionamento acima nunca foi
anotado em lugar nenhum que a ferramenta possa conferir. A referência completa das
variáveis está em [Configuração](Configuration-pt-BR.md).

## O que este sincronizador mostra sobre isso

As perguntas de capacidade têm uma tela específica: a tabela de **chaves virtuais**
do [Painel](Dashboard-pt-BR.md) e o modal de detalhe atrás do botão `(i)` de cada
linha. Campo a campo, com os nomes como o código escreve:

| Pergunta | Campo | Onde é lido | Rótulo no painel |
| :--- | :--- | :--- | :--- |
| O que a chave prometeu por minuto? | `rpmLimit`, `tpmLimit` | `VirtualKeyRecord.to_dict` | *Limite RPM*, *Limite TPM* (`locales/pt.json`) |
| Qual é o teto em dinheiro? | `maxBudget` | `VirtualKeyRecord.max_budget` | *Teto de orçamento* (`locales/pt.json`) |
| Quanto já queimou? | `spend` | `VirtualKeyRecord.spend` | *Gasto* (`locales/pt.json`) |
| Bateu no teto? | `healthStatus` = `over_budget` | `VirtualKeyRecord.health` | *Orçamento esgotado* (`locales/pt.json`) |
| Quantas chaves bateram? | `summarize` | `models.py` | contador do cabeçalho, `/api/status` |
| A cadeia declarada é coerente? | `capValue`, `capLevel`, `severity` | `evaluate` (`gateway.py`) | *Incoerências de limite* |

Quatro leituras fáceis de errar:

**`over_budget` é o sinal de saturação, e é um fato, não uma previsão.** Dispara
quando `spend >= max_budget`
`[FONTE: src/litellm_rtksync/models.py, VirtualKeyRecord.budget_exhausted]`,
constante `HEALTH_OVER_BUDGET` `[FONTE: src/litellm_rtksync/models.py]`, selo
montado a partir de `HEALTH_PRESENTATION`, em `render.py`. Uma chave que chega lá
todo período de orçamento está subdimensionada; uma que nunca chega perto é folga
que dá para passar para outra pessoa. Essa contagem, por chave e por período, é a
única evidência que fecha o laço; o resto é projeção.

**Um orçamento ausente lê *não declarado*, nunca "ilimitado".** Um valor ausente é
dado que falta, não uma promessa. Um orçamento `0` é outra coisa: um limite de
zero, como explica *Zero é um limite de zero* em
[Coerência dos limites](Rate-Limit-Coherence-pt-BR.md).

**`SEVERITY_UNCAPPED` diz que *aquela chave* não tem nada acima dela; leia com
precisão.** O nível de teto de uma chave é o time dela quando ela tem um, e o
padrão da plataforma só quando ela não tem
`[FONTE: src/litellm_rtksync/gateway.py, evaluate]`; o achado dispara quando esse
nível não declara nada para o campo
`[FONTE: src/litellm_rtksync/gateway.py, evaluate]`. Uma chave dentro de um time
com teto **não** levanta esse achado, por mais vazio que `PLATFORM_*` esteja. O
custo real de um nível de plataforma vazio é mais silencioso, e está no segundo
laço: um time só é comparado com a plataforma quando **os dois** valores existem;
caso contrário o campo é pulado
`[FONTE: src/litellm_rtksync/gateway.py, evaluate]`. Com `PLATFORM_*` em branco, um
time declarando 5.000 RPM sobre um tier Start nunca chega a ser examinado.
Dimensionar um tier e não escrevê-lo no ambiente não apenas omite um aviso:
desliga a verificação que teria pegado o seu erro.

**E a fronteira: o painel mostra os tetos declarados e o gasto acumulado; ele não
mostra `R_h` nem `T_in`.** O cliente lê `/key/list`, `/team/list`, `/model/info`,
`/health`, `/router/settings` e `/health/liveliness`, e nada além disso
`[FONTE: src/litellm_rtksync/gateway.py, GatewayClient]`; veja
[Arquitetura](Architecture-pt-BR.md) para saber por que a API administrativa é a
única superfície que ele toca. Para ritmo por hora e tokens por requisição,
consulte o log de gasto do próprio LiteLLM agrupado por hora (cada entrada já traz
chave, modelo e tokens) ou rode `tools/measure_agent_usage.py` sobre o seu
histórico de agente. É do mesmo log que sai o `c`, a única entrada acima que é
escolhida em vez de medida: conte **chaves distintas ativas num minuto, dividido
por `N`**, ao longo de uma semana de trabalho. Trocar esse chute por uma medição é
a coisa mais valiosa que você pode fazer com a tabela acima, porque `N` você já
sabe exatamente. É uma fronteira da ferramenta, não um buraco nela: ela valida o
que foi declarado, e declarar é o que se faz depois de medir.

## Dois relógios, e só um escala com o número de pessoas

| | Validade da chave | Capacidade |
| :--- | :--- | :--- |
| Campo | `expiresAt`, `remainingSeconds` (`VirtualKeyRecord`) | `max_budget`, `rpm_limit`, `tpm_limit` |
| Estado | `expiring_soon`, `expired` (`models.py`) | `over_budget` (`models.py`) |
| Sintoma | a requisição é recusada como não autenticada | 429, ou gasto congelado no teto |
| Solução | reemitir a chave | esperar o período do orçamento, ou subir o teto |
| Escala com o tamanho do time? | **Não** | **Sim** |

Uma chave que vence às 2 da manhã não é problema de capacidade, e comprar tier não
resolve. Os dois vivem no mesmo modal, e é exatamente por isso que se confundem.

## A restrição que não pode ficar enterrada

Tudo acima dimensiona **capacidade técnica**. Não autoriza compartilhar uma
assinatura, e o texto do provedor é explícito
`[FONTE: https://code.claude.com/docs/en/legal-and-compliance — lido em 12/09/2026]`:
*"OAuth authentication is intended exclusively for purchasers of Claude Free, Pro,
Max, Team, and Enterprise subscription plans…"* e *"Customers may not pay for,
resell, or intermediate Claude usage on their end users' behalf. Each end user
must authenticate with their own Anthropic API key, Claude subscription plan
credentials, or 3P inference provider credential."*

Para o caminho de assinatura isso fecha a pergunta sem medir nada: **doze devs,
doze assinaturas**, cada uma comprada e autenticada pelo seu titular. É a resposta
dos gateways irmãos, e as páginas deles a trazem.

**Este gateway é o caminho que o mesmo texto permite explicitamente**: *"This does
not restrict how customers provision and manage their own API keys … for use by the
customer's own authorized users."* Uma chave de API da organização, cobrada da
organização, repartida em chaves virtuais por time e por dev, é exatamente o
arranjo descrito, e a cadeia acima é como se mantém a repartição honesta.

Uma linha sobre saída de rede, porque é a forma dos irmãos e não desta: o que
chama atenção é várias contas saindo pelo mesmo endereço. Aqui o arranjo é uma
chave da organização, e no LiteLLM v1.115.0 o proxy veio do ambiente do contêiner
e valeu para a instância inteira: com as duas variáveis de proxy declaradas, todo
pedido a provedor passou por ele, menos os destinados aos hosts nomeados no
`NO_PROXY`, e nenhum dos cinco ajustes por modelo tentados mudou isso.
[Testar de onde o tráfego realmente sai](Egress-Testing-pt-BR.md) mostra como
conferir.

## Reproduzindo tudo

```bash
python3 tools/measure_agent_usage.py    # o seu perfil de demanda
python3 tools/sizing.py                 # as tabelas acima, com as suas constantes
```

O `tools/sizing.py` separa as entradas por procedência, e a separação é o ponto:
`PROFILES` é **medido** (um instantâneo copiado da rodada acima, carimbado em
`PROFILE_SOURCE`), `API_TIERS` é **publicado**, e `TEAM_SIZES`, `CONCURRENCY` e
`SLACK` são **escolhidos**: são os botões. Troque o perfil pela sua própria saída e
as tabelas se recalculam.

Os dois scripts são versionados de propósito: um número sem um script que o
reproduza vira, com tempo suficiente, um número inventado. Repare no que isso
compra e no que não compra: torna o **método** reproduzível, não os valores. O
perfil de demanda é o instantâneo de um corpus que cresce e nunca vai voltar
igual, e por isso está datado ao segundo lá em cima, em vez de ser apresentado como
constante. Já a tabela publicada de tiers e a aritmética do dimensionamento se
reproduzem exatamente.

O `tools/measure_agent_usage.py` lê **apenas** os campos numéricos de `usage`, o
`message.id` e o `timestamp`. Nenhum conteúdo de conversa é lido, agregado ou
impresso.

E para conferir o que foi de fato injetado no serviço, rode sempre
`docker compose config` com `--no-interpolate`; sem ele o comando imprime
`LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`, `DASHBOARD_PASSWORD` e `LITELLM_UI_PASSWORD` no seu
terminal:

```bash
docker compose -f docker-compose.example.yml config --no-interpolate
```
