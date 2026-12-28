# Coerência dos limites

[English](Rate-Limit-Coherence.md) | Português (Brasil) | [Español](Rate-Limit-Coherence-es.md)

Esta é a regra para a qual o projeto existe.

O LiteLLM aplica limites em três níveis: a **chave**, o **time** a que ela pertence e o teto que a
própria plataforma declarar. Na hora da requisição, vence o **mais restritivo** deles. O que ele
*não* faz é conferir se eles concordam quando você os configura.

## O que foi verificado

Contra um proxy de verdade, não um mock:

```
team 'restricted-team'  rpm_limit = 60
key  'key-above-cap'     rpm_limit = 600   ← aceita sem reclamar
```

A chave é criada, o cadastro diz 600, e o operador acredita ter 600. Toda requisição é medida contra
60. Nada no proxy, na UI ou na API diz o contrário. O número no cadastro é simplesmente ficção.

Relatado upstream: [BerriAI/litellm#40866](https://github.com/BerriAI/litellm/issues/40866).

## A regra

Uma frase, aplicada campo a campo:

> **Nenhum nível pode declarar um valor maior que o do nível acima dele.**
> **chave ≤ time ≤ padrão da plataforma.**

Uma chave que pertence a um time é comparada somente com o time dela, e o time com a plataforma. Uma
chave sem time é comparada com a plataforma. Quando o nível acima não declara valor para um campo, a
chave é listada como sem teto para ele, mesmo quando `PLATFORM_*` está definida e foi o time que
deixou o campo vazio.

Quatro campos carregam um teto, e cada um é verificado de forma independente:

| Campo | O que ele limita |
| :--- | :--- |
| `rpm_limit` | Requisições por minuto |
| `tpm_limit` | Tokens por minuto |
| `max_parallel_requests` | Requisições simultâneas |
| `max_budget` | Gasto no período do orçamento |

Uma chave pode declarar um valor *menor* que o do time dela: é um aperto deliberado, e nunca é
relatado. O achado só é levantado quando o valor declarado é **maior** que o teto que de fato vai
valer, ou quando é zero.

## Zero é um limite de zero

Um `0` em `max_budget`, `rpm_limit`, `tpm_limit` ou `max_parallel_requests` de uma chave ou de um time
é um limite de zero, não a ausência de limite. Medido no LiteLLM 1.115.0: uma chave com `max_budget: 0`
recebe HTTP 422 "Budget has been exceeded", e uma chave com `rpm_limit: 0` recebe HTTP 429 em toda
requisição. `tpm_limit`, `max_parallel_requests` e um zero num time seguem a mesma regra aqui, mas não
foram medidos ao vivo.

Por isso um zero é relatado como achado de severidade `incoherent`:

```
[limit] max_budget: key 'zeroed-key' declares 0 — a limit of zero: the gateway refuses every request of this key
```

Um campo ausente ou nulo continua *não declarado*. Um zero em `PLATFORM_RPM_LIMIT`,
`PLATFORM_TPM_LIMIT` ou `PLATFORM_MAX_BUDGET` continua significando *nenhum teto declarado*: são
configurações do sincronizador, não campos do gateway.

## O teto da plataforma

O nível de cima vem do ambiente, porque o LiteLLM não tem campo para ele:

```bash
PLATFORM_RPM_LIMIT=600
PLATFORM_TPM_LIMIT=200000
PLATFORM_MAX_BUDGET=500
```

Deixá-las vazias é **uma escolha, não um erro**. O `--status` lista uma chave sem nada acima como
`[UNCAPPED  ]` para aquele campo, o código de saída continua `0`, e a chave ainda é comparada com o
time.

É aqui que pousa o requisito de tenant contra plataforma: o padrão por tenant é o teto do time, o de
toda a plataforma é `PLATFORM_*`, e um tenant nunca pode declarar acima da plataforma. Nenhum gateway
aplica `PLATFORM_*`: um achado contra ele quer dizer que o valor declarado quebra essa política e
continua sendo o que vale.

## Como é um achado

Cada achado nomeia o campo, os dois valores e a consequência, nunca só "incoerente":

```
[limit] rpm_limit: key 'key-above-cap' declares 600, above the cap of 60
of team 'restricted-team' — in practice the cap applies, not what the key says
```

Uma chave sem apelido é identificada pelo token, **mascarado** até os seis últimos caracteres. Uma
chave é uma credencial; imprimi-la inteira para diagnosticar um limite trocaria um problema por outro
pior.

## No CI

O `--status` sai com `1` quando acha um limite incoerente ou um limite zero, e com `2` quando o proxy
não pôde ser lido ou a configuração é inválida:

```bash
litellmrtksync --status --url http://127.0.0.1:8083
```

Isso o torna usável como barreira: um pull request que introduz uma chave acima do teto do time falha
no pipeline em vez de ser descoberto em produção.

## O que ele não faz

Ele nunca corrige o número. Baixar o limite de uma chave muda o que um usuário real consegue fazer, e
essa decisão é de quem opera a plataforma, pelas próprias telas do LiteLLM.
