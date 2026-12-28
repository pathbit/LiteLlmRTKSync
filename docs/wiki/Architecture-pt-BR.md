# Arquitetura

[English](Architecture.md) | Português (Brasil) | [Español](Architecture-es.md)

Um processo. Um ciclo que lê a API administrativa do proxy, um conjunto de verificações sobre o que
voltou e uma página renderizada no servidor que mostra o resultado. Nenhuma cópia dos dados do
proxy, nenhuma fila, nenhum agente no proxy.

```
        ┌──────────────────────┐
        │  Proxy LiteLLM       │
        │  (Postgres/Prisma)   │
        └──────────┬───────────┘
                   │  API administrativa, só GET
                   ▼
   ┌───────────────────────────────────────────┐
   │ gateway.py  — a API administrativa,       │
   │               o ciclo e o que este        │
   │               gateway guarda e onde       │
   │ models.py   — dá forma às linhas          │
   │ credential_check.py — sonda ao vivo       │
   └───────────────┬───────────────────────────┘
                   │ achados
                   ▼
   ┌───────────────────────────────────────────┐
   │ web.py  — página renderizada no servidor  │
   │ logs.py — log persistente                 │
   └───────────────────────────────────────────┘
```

---

## Por que a API e nunca o banco

O LiteLLM guarda o estado em Postgres, atrás do Prisma. Ler o banco direto seria possível e é a
escolha errada por dois motivos:

**O esquema muda entre releases.** Uma coluna renomeada no upstream quebra um leitor que passou por
fora da API, em silêncio e no pior momento.

**Escrever pularia as invariantes.** O proxy aplica regras quando uma chave é emitida ou um limite é
definido. Uma escrita direta na tabela não passa por nenhuma delas. Este projeto é somente leitura de
qualquer forma, mas o raciocínio é o mesmo: a API é o contrato, a tabela é um detalhe de
implementação.

### O que ele chama

| Rota | O que volta |
| :--- | :--- |
| `/health/liveliness` | Se o proxy está no ar |
| `/key/list` | Chaves virtuais, paginadas até o fim |
| `/team/list` | Times e seus tetos |
| `/model/info` | Modelos cadastrados e seus `litellm_params` |
| `/router/settings` | Cadeias de fallback, mostradas no painel como combos de resiliência |
| `/health` | O veredito do proxy sobre a credencial de cada modelo, quando `CREDENTIAL_CHECK_ENABLED=1` |

Tudo GET. O sincronizador nunca escreve no proxy.

Dois detalhes:

- O `/key/list` precisa de **`return_full_object=true`**; sem ele devolve strings soltas, e toda
  verificação de limite fica sem nada para comparar.
- O `/model/info` responde **500**, e não 200 com lista vazia, numa instalação sem nenhum modelo
  cadastrado. Esse é um estado normal numa instalação nova; tratá-lo como falha quebraria o ciclo
  justamente da instalação que alguém acabou de criar. Cada seção degrada sozinha: um `/model/info`
  falhando não impede as verificações de chaves e times de relatar.

---

## O ciclo

1. **Coletar.** Chaves, times e modelos, cada um lido de forma independente, para que um endpoint com
   falha não cale os outros. Uma leitura que falha é registrada no log com a causa e entra na lista de
   erros do ciclo, e o `--once` então sai com `1`.
2. **Parar quando nada respondeu.** Sem nenhuma das três leituras, não há o que verificar.
3. **Verificar validade.** `LiteLLM_VerificationToken.expires` contra o momento atual e contra
   `REFRESH_MARGIN`. Vencidas e vencendo são relatadas separadamente. Uma validade ausente é *não
   declarada*, não "ilimitada"; uma que não pode ser lida aparece como `Validade ilegível`.
4. **Sondar credenciais.** O proxy é consultado (`GET /health`) para dar um veredito por modelo,
   quando `CREDENTIAL_CHECK_ENABLED=1`.
5. **Verificar coerência.** Campo a campo, chave ≤ time ≤ plataforma. Veja
   [Coerência dos limites](Rate-Limit-Coherence-pt-BR.md).
6. **Relatar.** Ao painel, ao log e, no `--status`, ao código de saída.

---

## Módulos

| Módulo | Responsabilidade |
| :--- | :--- |
| `gateway.py` | Tudo que sabe o que este gateway guarda e onde: a API administrativa (só GET; tolera 404 e 500 onde esses são estados normais) e o `SyncEngine`, que orquestra o ciclo. |
| `identity.py` | Nome, gateway, paleta, ícone, portas e nomes de cookie deste produto. |
| `models.py` | Transforma as linhas da API em objetos com as propriedades derivadas de que a tela precisa |
| `credential_check.py` | Sonda ao vivo de uma chave de provedor |
| `config.py` | O contrato de ambiente, e o diretório de dados criado na subida |
| `cli.py` | `--status`, `--once`, `--daemon` e o código de saída |
| `cron.py` | Agendador em segundo plano; mantém o histórico por ciclo com as ações que cada um produziu. |
| `web.py` | A página renderizada no servidor e as rotas dela |
| `boundary.py` | Verificações sobre o que chega da rede: conexões abertas, tempo de requisição, nomes de host, origens, endereços de proxy |
| `render.py`, `resources.py` | Renderização de HTML no servidor, e os arquivos e scripts que a página carrega |
| `pagination.py` | A janela de 10 por página que toda grade e todo popup de log compartilham. |
| `sso.py` | Login OIDC e SAML2, e a tela de configuração por trás deles. |
| `session.py`, `protection.py` | Cookie de sessão assinado; limite de tentativas, 429 e um desafio interativo contra robôs. |
| `auth.py` | Hash de senha e recuperação de emergência |
| `logs.py` | Log persistente com rotação e retenção |
| `prefs.py` | Preferências do painel (idioma, credencial gravada) |
| `messages.py`, `i18n.py` | Mensagens que o motor escreve, traduzidas quando a página as mostra (inglês, português, espanhol) |
| `legacy.py` | Rotas, campos de formulário, parâmetros de consulta e marcas de log antigos que continuam aceitos |

O `gateway.py` é o que este projeto acrescenta: é o único lugar que sabe que isto é o LiteLLM, e não
o 9Router ou o OmniRoute.

---

## Armazenamento

A única coisa escrita fica dentro do `DATA_DIR`: as preferências do painel, a credencial gravada, o
arquivo de recuperação e os logs. **O diretório é criado na subida**, então a credencial gravada
nunca vai parar fora do volume.

Nada do proxy é guardado em cache no disco. Todo ciclo lê do zero.
