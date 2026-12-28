# Acesso federado: OpenID Connect e SAML 2.0

[English](Single-Sign-On.md) | Português (Brasil)

O painel sempre teve uma porta: usuário, senha e uma credencial de recuperação de emergência. O
acesso federado acrescenta uma **segunda** porta ao lado dela. Só a substitui se você desligar o
**Login local**: com ele ligado, o formulário local continua na tela e funciona com o provedor de
identidade fora do ar.

Nada aqui vem ligado. Sem configuração, a tela de login é exatamente a de sempre, e as rotas
`/sso/...` respondem **404**, do mesmo jeito que qualquer endereço que nunca foi servido.

---

## Antes de começar: o endereço público precisa ficar parado

O acesso federado registra um **endereço de retorno** no provedor. Se esse endereço muda, toda
entrada passa a falhar com uma mensagem escrita pelo provedor, não por nós.

Isso descarta o túnel rápido: ele entrega um nome novo a cada subida (veja
[Remote Access](Remote-Access-pt-BR.md)). Use um **túnel nomeado** ou o **Tailscale**, e escreva essa
origem fixa no painel — é o primeiro campo da tela de configuração.

---

## Ligando

Entre com a senha local, abra **Configurações** na barra do cabeçalho e preencha a aba do provedor
que você usa. Salvar pede de novo a **senha atual do painel**, além da sessão que você já tem.

Esse pedido a mais não é cerimônia. Quem roubar uma sessão de oito horas poderia, sem ele, apontar
o painel para um provedor de identidade que controla, pôr o próprio endereço na lista de
autorizados e ficar com acesso permanente. A senha que ele não tem é o que impede isso.

Duas regras que a tela cobra e não abre mão:

- **Um provedor por vez.** Com dois emissores válidos, uma resposta de um pode ser aceita como se
  fosse do outro. Um emissor significa que há exatamente uma resposta legítima a comparar.
- **A lista de autorizados não pode ficar vazia.** "Entrar com o Google" sem filtro significa que
  toda conta Google do planeta entra. Informe ao menos um domínio ou um endereço, ou o painel
  recusa ligar o acesso federado.

---

## OpenID Connect com o Google Workspace, do começo ao fim

1. No console do Google Cloud, abra **APIs e serviços → Credenciais** e crie um
   **ID de cliente OAuth** do tipo *Aplicativo da Web*.
2. Em *URIs de redirecionamento autorizados*, cole o endereço de retorno que o painel mostra na
   tela de configuração. É a sua origem pública seguida de `/sso/oidc/callback`, e nada além
   disso:

   ```
   https://painel.exemplo.com/sso/oidc/callback
   ```

3. O Google devolve um **Client ID** e um **segredo do cliente**. Copie os dois.
4. De volta ao painel, na aba OpenID Connect:

   | Campo | Valor |
   | --- | --- |
   | Endereço público deste painel | `https://painel.exemplo.com` |
   | Emissor | `https://accounts.google.com` |
   | Identificador do cliente | o que o Google deu |
   | Segredo do cliente | o que o Google deu |
   | Escopos | `openid email profile` |
   | Domínios autorizados | `exemplo.com` |

5. Digite a senha do painel e salve. Saia, e a tela de login passa a ter o botão
   **Entrar com accounts.google.com** ao lado do formulário de senha.

O mesmo formato serve para qualquer provedor que publique um documento de descoberta — Microsoft
Entra ID, Okta, Authentik, Keycloak. Só o emissor muda; o Entra ID, por exemplo, usa
`https://login.microsoftonline.com/<seu tenant>/v2.0`.

### O segredo nunca volta para a tela

O segredo do cliente é gravado num arquivo com modo `0600` dentro do `DATA_DIR`, ao lado da
credencial de recuperação. Nunca vai para o banco de preferências, nunca vai para o log, nunca
entra numa página.

A tela mostra `••••••••` e um campo para substituí-lo. **Salvar com esse campo em branco mantém o
segredo que já existe** — o campo nasce vazio a cada visita justamente porque nunca reexibe o valor
guardado, e apagar o segredo por causa disso desligaria o acesso federado em silêncio.

Ele também pode vir do ambiente, em `OIDC_CLIENT_SECRET`. O ambiente vence o arquivo, e quando é
ele quem manda a tela mostra o campo travado, como `DASHBOARD_PASSWORD` já se comporta.

---

## SAML 2.0

O painel usa o extra `saml` do Python. Para ativá-lo no contêiner, execute na raiz:

```bash
docker build --build-arg ENABLE_SAML=1 -t litellmrtksync:saml .
```

No serviço do sincronizador do Compose, use `image: litellmrtksync:saml`. A imagem padrão mantém apenas a opção OIDC.

O [exemplo Keycloak em Docker](https://github.com/pathbit/9RTKSync/blob/main/examples/saml-keycloak/README.pt-BR.md) registra os três painéis de teste. Nesse exemplo, o descritor do realm está em `http://localhost:19557/realms/rtksync-lab/protocol/saml/descriptor`.

No Keycloak, crie um cliente SAML com o Entity ID do painel em `/sso/saml/metadata` e a URL de POST em `/sso/saml/acs`. Habilite a assinatura da resposta e da asserção, selecione NameID no formato e-mail e deixe a asserção sem criptografia. Desative **Client signature required** nesse cliente. O painel envia a solicitação por HTTP-Redirect. Copie do descritor público do realm o Entity ID, a URL de SSO HTTP-Redirect e o certificado de assinatura. No painel, preencha esses campos, a URL base e a lista de e-mails ou domínios permitidos. O painel disponibiliza os metadados do SP a operadores autenticados.

---

## Quando o provedor de identidade cai

Quatro saídas independentes, na ordem em que se deve tentar:

1. **O formulário local fica enquanto o Login local estiver ligado.** Usuário e senha entram com
   o provedor vivo ou morto.
2. **A credencial de recuperação continua valendo** depois de a senha ser definida — veja
   [Authentication](Authentication.md). No formulário ela também pede o **Login local** ligado; por
   Basic Auth entra sempre.
3. **`SSO_DISABLED=1` no ambiente** vence o banco sem tocar nele. Recrie o container com a variável
   e a tela de login volta ao formulário puro.
4. **A porta que não é HTML continua aberta.** `curl`, cron e monitoramento usam Basic Auth e
   nunca passam pelo acesso federado. Com o **Login local** desligado, ela aceita só a credencial
   de recuperação.

```bash
docker compose -f docker-compose.example.yml up -d --force-recreate litellmrtk-sync
```

---

## O que é conferido antes de emitir sessão

Nesta ordem, parando na primeira falha, e sempre com a mesma mensagem genérica na tela —
distinguir "state errado" de "endereço fora da lista" conta ao atacante até onde ele chegou:

1. um teto próprio por endereço, do tamanho do do formulário de login, respondendo **429** com `Retry-After`;
2. o cookie de estado está presente, íntegro e ainda não foi gasto;
3. o `state` da query bate com o do cookie, comparado em tempo constante;
4. o código é trocado no ponto de tokens com prova de chave, sempre S256;
5. o token de identidade diz vir do emissor configurado, carrega a nossa audiência, está dentro da
   validade e repete o número de uso único que enviamos;
6. o ponto de informações do usuário confirma o mesmo sujeito e que o endereço foi verificado;
7. o endereço está na lista de autorizados.

Só então o painel emite **o mesmo cookie assinado que o formulário de senha emite** — não existe
uma segunda forma de sessão. O pouso é uma página simples com atualização para `/`; nenhum
parâmetro vindo do provedor vira destino. A lista é lida de novo a cada pedido: tirar a pessoa dela,
ou desligar o acesso federado, encerra na hora a sessão que ela tinha aberta. A sessão é emitida
para `sso:<e-mail>`, e um nome de usuário local nesse formato é recusado ao salvar as credenciais
do painel.

| Rota | Sessão | Para que serve |
| --- | --- | --- |
| `/sso/oidc/start` | pública | manda o navegador ao provedor |
| `/sso/oidc/callback` | pública | o provedor manda o navegador de volta |
| `/sso/saml/start` | pública | o mesmo, para SAML |
| `/sso/saml/acs` | pública | onde o provedor entrega a asserção |
| `/sso/saml/metadata` | exigida | descrição do serviço, baixada autenticado |
| `/actions/sso` (POST) | exigida, mais a senha local | grava a configuração |

As quatro rotas públicas são públicas porque a ida e a volta ao provedor acontecem antes de existir
sessão — criar uma é exatamente para o que elas servem. Mesmo assim respondem 404 enquanto o acesso
federado estiver desligado,
e a página de outro site que embute uma delas recebe **403**, sem nada contado.

---

## Fora de escopo, declarado

- **Saída federada.** Sair encerra apenas a sessão do painel. A sessão no provedor continua aberta, então
  o clique seguinte no botão de entrada volta sem pedir nada. Isso é comportamento, não defeito.
- **Asserção SAML criptografada.** O painel não guarda chave privada para decifrá-la.
- **Requisição de autenticação assinada** ao provedor: quase nenhum provedor exige, e uma delas
  custaria mais uma chave privada para guardar.
