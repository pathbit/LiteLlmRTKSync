# Correções no upstream

[English](Upstream-Fixes.md) | Português (Brasil) | [Español](Upstream-Fixes-es.md)

O que foi encontrado no LiteLLM ao construir este sincronizador, e o que foi relatado de volta.

A regra que seguimos: descrever o comportamento, mostrar como reproduzir, e nunca repetir uma política de
provedor que não podemos verificar.

---

## Um limite de chave acima do limite do time é aceito em silêncio

**Relatado:** [BerriAI/litellm#40866](https://github.com/BerriAI/litellm/issues/40866)

**O que acontece.** Uma chave virtual pode declarar `rpm_limit=600` pertencendo a um time com teto de
`rpm_limit=60`. A chave é criada, a API a devolve, a UI mostra 600. Toda requisição é medida contra 60.

**Por que importa.** O teto mais restritivo do caminho sempre vence, o que está certo. O que falta é
qualquer sinal de que os dois números discordam. Quem configurou a chave acredita ter provisionado 600, e a
diferença só aparece como um estrangulamento sem explicação; nesse ponto o cadastro e o comportamento dizem
coisas diferentes e ninguém sabe em qual confiar.

**Reprodução**, contra um proxy de verdade:

```bash
curl -s -X POST "$LITELLM_URL/team/new" \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"team_alias":"restricted-team","rpm_limit":60}'

curl -s -X POST "$LITELLM_URL/key/generate" \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"key_alias":"key-above-cap","team_id":"<id>","rpm_limit":600}'
```

A segunda chamada tem sucesso. Nenhum aviso, nenhum campo sinalizado.

**O que este projeto faz a respeito.** Relata a divergência, campo a campo, nomeando os dois valores e qual
deles vale. Nunca corrige o número: baixar um limite muda o que um usuário real consegue fazer, e essa
decisão é do operador. Veja [Coerência dos limites](Rate-Limit-Coherence-pt-BR.md).

---

## `/model/info` responde 500 numa instalação sem modelos

**O que acontece.** Um proxy recém-criado sem modelo cadastrado devolve **HTTP 500** no `/model/info`, em
vez de 200 com uma lista vazia.

**Por que importa para um cliente.** "Sem modelos" é um estado perfeitamente normal para uma instalação que
alguém acabou de criar. Um cliente que trata qualquer 500 como falha quebra o ciclo inteiro justamente na
instalação com mais chance de ser inspecionada primeiro.

**O que este projeto faz a respeito.** `list_models()` devolve uma lista vazia em 404 e 500, e cada seção do
ciclo se degrada de forma independente: um `/model/info` com falha não impede as verificações de chave e de
time de relatar.

---

## `/key/list` devolve strings a menos que se peçam objetos

**O que acontece.** Sem `return_full_object=true`, o endpoint devolve os identificadores de chave como
strings soltas. Com ele, objetos completos, incluindo `expires`, os campos de limite e a associação de time.

**Por que importa.** Toda verificação deste projeto precisa do objeto. Um cliente escrito contra a resposta
padrão não tem, em silêncio, nada para comparar e relata uma instalação saudável porque não achou problemas,
quando não conseguiu procurar nenhum.

**O que este projeto faz a respeito.** Sempre envia o parâmetro, e pagina até o fim em vez de presumir que a
primeira página é o conjunto inteiro.

---

## Não relatado, e por quê

**Nenhum OAuth de consumo para renovar.** Isto não é um bug; é uma diferença de projeto em relação aos
gateways irmãos, e o motivo de este projeto verificar em vez de renovar. Está documentado na
[Home](Home-pt-BR.md) para que ninguém chegue esperando um conserto de `expires_at` que não pode existir
aqui.

**`0` como limite.** O proxy o aplica como limite de zero, que é o que o cadastro diz, então não há nada a
corrigir upstream. O sincronizador o relata; veja [Coerência dos limites](Rate-Limit-Coherence-pt-BR.md).
