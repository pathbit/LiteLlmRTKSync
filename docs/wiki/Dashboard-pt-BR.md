# Painel

[English](Dashboard.md) | Português (Brasil) | [Español](Dashboard-es.md)

Uma única página renderizada no servidor. O HTML é montado no servidor com os dados já embutidos: **o
navegador nunca consulta o proxy**, e nenhum endpoint serve o estado do LiteLLM a uma requisição não
autenticada. Funciona com JavaScript desativado; o jQuery está ali por conforto, não para a correção.

Disponível em `http://localhost:9093` quando `ENABLE_WEB_DASHBOARD=1` (porta `9090` dentro do
contêiner, publicada em `9093` para que os três painéis RTKSync possam rodar lado a lado).

---

## O que a página mostra

**Métricas operacionais.** Quatro contadores: chaves virtuais, times, chaves vencendo ou vencidas e
incoerências de limite. Um contador que o último ciclo não conseguiu ler aparece como traço, nunca como
zero: depois de um ciclo falho, chaves virtuais e times mostram o que o painel consegue ler agora. Uma
tabela cuja lista o proxy não entregou diz isso, em vez de dizer que nada está cadastrado.

**Chaves virtuais.** Cada chave com a contagem regressiva da validade. Uma chave cuja validade já passou
fica separada de uma que só está dentro da margem: elas pedem ações diferentes. Uma chave **sem validade
declarada** é relatada como *não declarada*, nunca como "ilimitada": um valor ausente é dado que falta,
não uma promessa de eternidade. Uma chave com limite zero aparece como bloqueada ou com o orçamento
estourado, não como ativa.

**Identificação sem exposição.** Uma chave com apelido é mostrada pelo apelido. Uma chave sem apelido só
tem o token como identificador, e o token é mostrado **mascarado até os seis últimos caracteres**. Uma
chave é uma credencial; imprimi-la inteira para deixar uma tabela legível trocaria um problema por outro
pior.

**Modelos.** O que está cadastrado e se cada um carrega uma credencial: *se*, nunca qual. A célula de
procedência lê `Credencial nomeada` quando o modelo está ligado a uma, e **`Não exposta pelo gateway`**
caso contrário: o `GET /model/info` executa `pop("api_key", None)` antes de responder, então um modelo com
uma chave inline perfeitamente válida chega aqui indistinguível de um sem credencial nenhuma. Chamar isso
de "nenhuma declarada" mandaria o operador procurar uma configuração que já está no lugar.

**O veredito da credencial vem do proxy.** Como o cadastro nunca traz a chave, a coluna de status pergunta
ao `GET /health` do próprio proxy, que faz uma chamada real a cada provedor com a chave que ele de fato
guarda, e traduz a resposta em `Aceita`, `Recusada`, `Rate limit` ou `Inacessível`. Um modelo que o
gateway não julgou continua `Não verificada`, porque inventar um veredito é pior do que admitir a lacuna.
O caminho inteiro roda sob `CREDENTIAL_CHECK_ENABLED` e custa uma chamada real ao provedor por modelo por
ciclo. Para vê-lo com dados reais, veja a [Bancada de testes](Test-Bench-pt-BR.md).

O OpenCode Go responde à verificação de saúde com `400 MissingSessionID`, então as chaves dele aparecem
como não julgadas. Acrescente `extra_headers: {"x-opencode-session": "<any fixed value>"}` aos
`litellm_params` do deployment para obter um veredito.

**A coluna de time traz o apelido, não o id cru.** O `/key/list` devolve `team_alias` nulo em toda chave,
então o nome é cruzado a partir do `/team/list` na hora da renderização. O id fica no `title` da célula, e
um time que o proxy não listou mostra o id.

**Um botão de detalhe por linha.** Cada linha das duas tabelas termina numa coluna estreita `(i)` que abre
um modal com o detalhe completo: para uma chave virtual, o time, o instante da expiração, `rpm_limit`,
`tpm_limit`, o teto de orçamento e os modelos que ela pode chamar; para um modelo, o provedor, a base da
API e de onde vem a credencial. É o mesmo padrão dos irmãos, pelo mesmo motivo: um limite ou um endereço
espremido numa célula empurrava as colunas legíveis para fora da tela. O que está ausente lê *Não
declarado*, nunca "ilimitado", e a chave em si nunca aparece.

**Coerência dos limites.** A tela conta as incoerências de limite e as lista nos **Logs** do agendador; o
`--status` imprime cada uma com o campo, os dois valores e a consequência. Veja
[Coerência dos limites](Rate-Limit-Coherence-pt-BR.md).

**Liveness do proxy.** Um cartão contra `/health/liveliness`, para que "o painel está no ar" e "o proxy
está no ar" nunca sejam confundidos. Ele também lê OFFLINE enquanto a leitura mais recente de
`/key/list` ou `/team/list` é recusada, como descrito em `/healthz` na
[Solução de problemas](Troubleshooting-pt-BR.md).

**Agendador de inspeção.** Mostra a próxima execução, quantos achados se acumularam e o resultado do
último ciclo. O botão **Logs** abre o histórico: uma entrada por ciclo, cada uma com as ações que aquele
ciclo produziu, como um limite acima do teto, uma chave de provedor recusada ou uma rota que não pôde ser
lida. Sem ele, um contador em zero não se distingue de um ciclo que falhou. `CRON_ENABLED=0` para o laço
automático; o botão **Executar agora** e o histórico continuam funcionando.

**Um só disparo de ciclo.** O botão **Sincronizar agora** do cabeçalho e o **Executar agora** do cartão do
agendador enviam a mesma rota, `/actions/cron`.

---

## Rotas

| Rota | Método | Finalidade |
| :--- | :--- | :--- |
| `/healthz` | GET | Sonda de saúde sem autenticação. `200 OK`, ou `503 LITELLM_UNREACHABLE` quando o proxy não responde ou a API administrativa dele não pode ser lida |
| `/` | GET | O painel |
| `/api/status` | GET | Contadores e o resumo das chaves em JSON, incluindo o booleano `gatewayReachable`. Veja [Status em JSON](#status-em-json) |
| `/api/cron-status` | GET | Estado do agendador e histórico de execuções em JSON |
| `/actions/refresh` | POST | Recarregar a página a partir do último estado conhecido |
| `/actions/cron` | POST | Rodar um ciclo agora, pelo agendador: o botão principal do cabeçalho |
| `/actions/test-gateway` | POST | Sondar a liveness do proxy agora mesmo |
| `/actions/language` | POST | Gravar o idioma da interface |
| `/actions/credentials` | POST | Trocar a senha do painel |
| `/credentials-updated` | GET | Página de confirmação depois de uma troca de senha |

Só `/healthz`, a tela de login, a confirmação de troca de senha abaixo, o `robots.txt`, o favicon e a ida
e volta do login único são abertos; todo o resto precisa de sessão ou Basic Auth. O `/healthz` é aberto
porque é o que o `HEALTHCHECK` do contêiner chama, e não revela nada além de se o proxy pode ser lido.

O `/credentials-updated` é servido **antes** da checagem de autenticação de propósito: a troca de senha
acabou de encerrar todas as sessões, e exigir uma ali mandaria o operador para a tela de login sem dizer
que a troca deu certo.

### Status em JSON

O `GET /api/status` responde com o último ciclo:

| Campo | Tipo | Significado |
| :--- | :--- | :--- |
| `lastCycleFailed` | booleano | O último ciclo não conseguiu ler tudo o que precisava |
| `timestamp` | string ou `null` | Quando esse ciclo rodou, `null` antes do primeiro |
| `keys`, `teams`, `models`, `expiring`, `invalidCredentials`, `limitFindings` | inteiro ou `null` | Os contadores desse ciclo; `null` para o que não pôde ler (`invalidCredentials` também quando o `/health` do proxy não deu veredito), e todos eles antes do primeiro ciclo |
| `summary` | objeto | Chaves por estado; vazio quando as chaves não foram lidas |

`null` quer dizer desconhecido, não zero: um monitor que soma esses valores precisa distinguir os dois.

---

## Idioma

Instalações novas começam em inglês, com português e espanhol no seletor de bandeiras; uma instalação
atualizada da 1.1.0 em que ninguém tinha escolhido idioma continua em português. A escolha é gravada no
servidor, no banco de preferências do próprio painel, então sobrevive a uma troca de navegador e a uma
limpeza de cache.

O que um ciclo escreve também segue o idioma: o cartão offline, o log do ciclo, as incoerências de limite
e o veredito de cada modelo. O arquivo de log, o `--status` e as rotas JSON continuam em inglês, e o que um
provedor ou o proxy respondeu é citado como chegou.

Os ícones de bandeira vêm do `flag-icons` no jsDelivr; a Content-Security-Policy libera esse host para
imagens justamente para que as bandeiras sejam renderizadas.

---

## Segurança da própria página

- **Cabeçalhos de segurança em toda resposta**, inclusive no `401` que os scripts recebem, com uma
  **Content-Security-Policy** entre eles.
- **`POST` de outra origem é recusado**: veja
  [Autenticação](Authentication-pt-BR.md#requisições-de-outra-origem).
- **Nenhuma credencial chega a um corpo de resposta, a uma linha de log ou a um banner**: nem a master key,
  nem uma chave virtual, nem a senha do painel.

---

## Trocar a senha

O formulário grava a nova senha no armazenamento do próprio painel, dentro do diretório de dados. Ele pede
a atual, exceto numa sessão aberta com a credencial de recuperação.

Se `DASHBOARD_PASSWORD` está definida no ambiente, o ambiente é a fonte da verdade e o painel **recusa** a
troca com um aviso explícito: *As credenciais deste painel são gerenciadas fora dele. Altere-as onde o
serviço é configurado e reinicie-o.* Aceitá-la seria pior: a troca pareceria funcionar e se perderia na
próxima recriação.

Veja [Autenticação](Authentication-pt-BR.md).

---

## Chegar à UI administrativa do próprio gateway

O proxy LiteLLM traz a própria interface administrativa, e ela **não** é o painel deste sincronizador. São
dois produtos diferentes em dois endereços diferentes; confundi-los custa uma tarde. No compose de exemplo
eles compartilham o usuário, cada um com a sua senha:

| | Endereço | Credencial |
| :--- | :--- | :--- |
| Painel deste sincronizador | `http://127.0.0.1:9093/` | `DASHBOARD_USER` / `DASHBOARD_PASSWORD` |
| UI administrativa do próprio LiteLLM | `http://127.0.0.1:8083/ui/login/` | `DASHBOARD_USER` / `LITELLM_UI_PASSWORD`, que o compose de exemplo entrega ao proxy como `UI_USERNAME` / `UI_PASSWORD` |

Medido no LiteLLM 1.115.0: com essas duas variáveis definidas o login recusou a `LITELLM_MASTER_KEY` e
aceitou só esse par; com as duas sem definir, aceitou `admin` com a master key como senha. Nos dois casos o
login entrega ao navegador uma chave com o papel `proxy_admin`, então essa senha administra o proxy
inteiro: veja [Acesso remoto](Remote-Access-pt-BR.md).

**Use `/ui/login/`, com a barra no final.** No LiteLLM 1.115.0 o antigo `/sso/key/generate` não mostra mais
formulário: respondeu `303` para `/ui/login`, e `/ui/login` sem a barra respondeu `307` para o endereço
acima.

**Uma armadilha que vale conhecer:** a UI administrativa guarda a chave virtual que está usando no
armazenamento do próprio navegador. Recrie o banco do proxy, que é o que o `docker compose down -v` faz, e
essa chave deixa de existir, enquanto o navegador continua enviando-a. Toda chamada passa a responder:

```
{"error":{"message":"Authentication Error, Invalid proxy server token passed.
 Received API Key = sk-...  Unable to find token in cache or
 `LiteLLM_VerificationTokenTable`","type":"token_not_found_in_db","code":"401"}}
```

Nada está quebrado: o navegador está segurando uma credencial que o banco não conhece mais. Limpe os dados
do site para essa origem, ou abra a tela de login de novo, e ela pede usuário e senha do zero.
