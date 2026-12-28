# Bancada de testes

[English](Test-Bench.md) | Português (Brasil) | [Español](Test-Bench-es.md)

Um proxy LiteLLM recém-criado não tem nada que valha a pena olhar. Nenhuma chave carrega validade,
nenhum modelo carrega uma credencial legível, nenhum time está acima de um teto. Abra o painel contra
ele e toda célula interessante é honesta e vazia:

```
Remaining    Expiry unknown
Credential   Not exposed by the gateway
Status       Not checked
```

Nada disso é defeito do painel. É a ausência de dados do outro lado, e ela torna o sincronizador
impossível de exercitar, porque não há nada para ele encontrar.

O `tools/seed_test_bench.py` cria o outro lado.

## O que ele monta

| Objeto | Nome | Por que existe |
| :--- | :--- | :--- |
| Time | `bench-team-strict` | rpm 60 / tpm 20.000 / orçamento 5 — fica abaixo do teto da plataforma |
| Time | `bench-team-relaxed` | rpm 300 / tpm 400.000 / orçamento 250 — **acima** dele, nos três campos |
| Chave | `bench-key-active` | 30 dias de validade → `Ativo` |
| Chave | `bench-key-renewing` | 14 minutos contra uma margem de 15 minutos → `Expirando` |
| Chave | `bench-key-expired` | um segundo de validade → `Expirado`, e ainda cadastrada |
| Chave | `bench-key-incoherent` | rpm 600 dentro de um time com teto de 60 → um achado de limite |
| Chave | `bench-key-blocked` | criada bloqueada → `Bloqueada` |
| Credencial | `bench-cred-<provider>` | credencial nomeada, valor lido do ambiente |
| Modelo | `bench-<provider>-<model>` | provedor real, ligado à credencial nomeada |

Todo objeto carrega o prefixo `bench-`. Esse prefixo é o contrato com o `--cleanup`: ele apaga os
objetos `bench-`, e os `bancada-` da versão 1.1.0 e anteriores, e nada mais.

## Como rodar

```bash
docker compose -f docker-compose.example.yml --env-file .env up -d
python3 tools/seed_test_bench.py
docker compose -f docker-compose.example.yml --env-file .env restart litellmrtk-sync
```

O reinício não é enfeite. A tabela de chaves virtuais é lida ao vivo em cada carregamento da página, mas a
tabela de modelos vem do último ciclo concluído; sem um novo ciclo, os modelos mantêm o veredito que
tinham antes de a bancada existir.

| Flag | Efeito |
| :--- | :--- |
| *(nenhuma)* | cria o que estiver faltando; rodar duas vezes não cria nada na segunda |
| `--check` | imprime o estado atual e não escreve nada |
| `--cleanup` | apaga os objetos da bancada (prefixos `bench-` e `bancada-`), e só esses |
| `--retire-demo` | remove também os objetos de demonstração feitos à mão que a bancada substitui, nomeados um a um |
| `--env-reference` | grava a credencial como `os.environ/NAME`; veja a limitação abaixo |
| `--url` | o endereço do proxy, quando não é `http://127.0.0.1:8083` |

## De onde vêm os segredos

O script não guarda nenhum. Ele lê `GROQ_API_KEY`, `MISTRAL_API_KEY` e `GEMINI_API_KEY` do ambiente,
recorrendo ao `.env` do repositório, que está no gitignore. Um provedor cuja variável está vazia é pulado
com um aviso: sem modelo, sem credencial, sem falha.

Os composes não as passam ao contêiner do **proxy**. Para que um modelo aponte para `os.environ/NAME` em
vez de guardar o segredo no banco do proxy, adicione `- NAME` ao `environment` do serviço do proxy.

## Duas limitações que você vai encontrar, e o que a tela diz sobre elas

### O gateway remove a chave de API do modelo — ele não a mascara

O `GET /model/info` executa `remove_sensitive_info_from_deployment`, que faz
`litellm_params.pop("api_key", None)` antes de qualquer mascaramento. O campo não chega redigido; ele
simplesmente não chega. Nem o segredo nem uma referência `os.environ/NAME` sobrevivem à viagem.

Duas consequências:

* um modelo com uma chave inline perfeitamente válida lê, pela API, exatamente como um modelo sem
  credencial nenhuma. O painel diz **"Não exposta pelo gateway"**, a afirmação honesta do que
  aconteceu;
* a credencial não pode ser validada pelo cadastro, porque o cadastro não tem credencial. O veredito vem
  do `GET /health` no próprio proxy, que faz uma chamada real a cada provedor com a chave que ele de fato
  guarda. `Aceita`, `Recusada`, `Rate limit` e `Inacessível` na tabela de modelos são essa resposta,
  traduzida. Roda sob `CREDENTIAL_CHECK_ENABLED`, e custa uma chamada real ao provedor por modelo por
  ciclo.

Uma **credencial nomeada** é a única procedência que sobrevive, porque `litellm_credential_name` está na
lista de exceções do mascarador. Por isso a bancada liga todo modelo a uma.

### Uma credencial nomeada não resolve `os.environ/`

O `CredentialAccessor.get_credential_values` devolve o valor armazenado literalmente; ele nunca passa
pelo `get_secret`. Escreva `os.environ/GROQ_API_KEY` numa credencial nomeada e o provedor recebe essa
string literal e responde `Invalid API Key`. A referência *é* resolvida quando está em
`litellm_params.api_key` no modelo, mas então o `/model/info` remove o campo, e a procedência desaparece
da tela de novo.

Então os dois objetivos são mutuamente exclusivos no LiteLLM 1.100.1:

| Caminho | Funciona em execução | Visível no painel |
| :--- | :--- | :--- |
| `litellm_params.api_key = os.environ/NAME` | sim | não — o campo é removido |
| Credencial nomeada com o valor | sim | sim — `Credencial nomeada` |
| Credencial nomeada com `os.environ/NAME` | **não** | sim |

A bancada escolhe a linha do meio por padrão. O `--env-reference` escolhe a de baixo, e existe para o dia
em que o upstream consertar isso.

## Estados transitórios

A `bench-key-renewing` nasce um minuto dentro da janela atual de renovação, então lê `Expirando` até a
janela se fechar e `Expirado` depois disso. É essa a ideia: o estado é real, não simulado. É também a única
célula da bancada que se degrada sozinha, então é o único objeto que o script reavalia em vez de pular pelo
apelido:

```bash
python3 tools/seed_test_bench.py      # rearma a chave se ela saiu da janela de renovação
```

A chave traz `"ephemeral": True` no desenho dela. A cada execução o script lê o `expires` ao vivo e a
rearma (apaga e recria) sempre que o tempo restante acabou ou é maior que `REFRESH_MARGIN`. A `duration`
dela é derivada dessa mesma margem (`margin - 60s`, com piso de 60s), nunca escrita à mão: um `14m` fixo
ficaria *fora* de uma margem de, digamos, 600s, e a chave seria rearmada em toda execução: idempotência
perdida, e a tela mostrando `Ativo` onde `Expirando` era justamente o ponto. A margem é lida no momento da
chamada, não na importação, então um valor que só existe no `.env` é respeitado em vez de ser
silenciosamente substituído pelo padrão de 900s.

Todo outro objeto é pulado enquanto o apelido dele existir, então uma segunda execução continua sem
escrever nada:

```
= team 'bench-team-strict' already exists
= key 'bench-key-active' already exists
```

Sem isso, a idempotência por apelido pularia a chave expirada para sempre e a tela perderia o estado
`Expirando` permanentemente, o único estado que a margem de renovação existe para mostrar.

## Exercitando o detector de limites

A comparação entre time e plataforma é pulada por inteiro enquanto os tetos da plataforma estão vazios.
Defina-os no `.env` e recrie o sincronizador:

```
PLATFORM_RPM_LIMIT=120
PLATFORM_TPM_LIMIT=200000
PLATFORM_MAX_BUDGET=100
```

A `bench-team-relaxed` então excede os três, e a `bench-key-incoherent` excede o próprio time em mais
dois: cinco achados onde um proxy vazio não produz nenhum. Veja
[Coerência dos limites](Rate-Limit-Coherence-pt-BR.md) para a regra em si.

## Verificando na tela, não na API

Uma API devolver `200` não prova nada sobre o painel. Leia a página: os rótulos abaixo são os em inglês,
com que uma instalação nova começa. Uma instalação atualizada pode estar em português: escolha inglês no
seletor de bandeiras antes:

```bash
curl -s -u "admin:$DASHBOARD_PASSWORD" http://127.0.0.1:9093/ > /tmp/dashboard.html
grep -o "Expiry unknown" /tmp/dashboard.html | wc -l
grep -o "Not exposed by the gateway" /tmp/dashboard.html | wc -l
grep -o "Not checked" /tmp/dashboard.html | wc -l
```

Conte ocorrências, não linhas: várias células compartilham uma linha no HTML renderizado, e `grep -c`
esconde a diferença.
