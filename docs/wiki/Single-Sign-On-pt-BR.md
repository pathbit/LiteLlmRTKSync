# Entrada federada: OpenID Connect e SAML 2.0

[English](Single-Sign-On.md) | Português (Brasil) | [Español](Single-Sign-On-es.md)

**Provedores OIDC privados.** Por padrão, o painel se conecta diretamente a endereços HTTPS públicos. Para um provedor interno, defina `OIDC_PRIVATE_ORIGINS` no ambiente do serviço com as origens exatas separadas por vírgulas (por exemplo, `https://idp.interno:8443`). Inclua o protocolo e a porta explícita, sem o caminho. Reinicie o serviço antes do teste. HTTP só é aceito em origens de loopback listadas explicitamente.

O painel sempre teve uma porta: usuário, senha e uma credencial de recuperação de emergência. A
entrada federada acrescenta uma **segunda** porta ao lado dela. Ela só substitui a primeira se você
desligar o **Login local**: com ele ligado, o formulário local continua na tela e funciona quando o
provedor de identidade está inacessível.

Nada aqui vem ligado. Sem configuração, a tela de login é exatamente a de sempre, e as rotas
`/sso/...` respondem **404**, do mesmo jeito que qualquer endereço que nunca foi servido.

---

## Antes de começar: o endereço público precisa ficar parado

A entrada federada registra um **endereço de retorno** no provedor. Se esse endereço muda, toda
entrada passa a falhar com uma mensagem escrita pelo provedor, não por nós.

Isso descarta o quick tunnel: ele entrega um nome de host novo a cada subida (veja
[Acesso remoto](Remote-Access-pt-BR.md)). Use um **túnel nomeado** ou o **Tailscale**, e escreva essa
origem fixa no painel: é o primeiro campo da tela de configuração.

---

## Ligando

Entre com a senha local, abra **Configurações** na barra do cabeçalho e preencha a aba do provedor
que você usa. Salvar pede de novo a sua **senha atual do painel**, além da sessão que você já
tem.

Esse pedido a mais não é cerimônia. Quem roubar uma sessão de oito horas poderia, sem ele, apontar o
painel para um provedor de identidade que controla, pôr o próprio endereço na lista de autorizados e
ficar com acesso permanente. A senha que essa pessoa não tem é o que impede isso.

Duas regras que a tela impõe e das quais não abre mão:

- **Um emissor por protocolo.** OpenID Connect e SAML 2.0 podem estar ligados ao mesmo tempo, cada um
  com o seu provedor. Uma resposta só é comparada com o provedor configurado para o protocolo dela.
- **A lista de autorizados não pode ficar vazia.** "Entrar com Google" sem filtro significa que toda
  conta Google do planeta entra. Informe ao menos um domínio ou um endereço, ou o painel se recusa a
  ligar a entrada federada.

---

## OpenID Connect com o Google Workspace, do começo ao fim

1. No console do Google Cloud, abra **APIs e serviços → Credenciais** e crie um
   **ID de cliente OAuth** do tipo *Aplicativo da Web*.
2. Em *URIs de redirecionamento autorizados*, cole o endereço de retorno que o painel mostra na tela
   de configuração. É a sua origem pública seguida de `/sso/oidc/callback`, e nada mais:

   ```
   https://panel.example.com/sso/oidc/callback
   ```

3. O Google entrega um **Client ID** e um **segredo do cliente**. Copie os dois.
4. De volta ao painel, na aba OpenID Connect:

   | Campo | Valor |
   | --- | --- |
   | Endereço público do painel | `https://panel.example.com` |
   | Emissor (issuer) | `https://accounts.google.com` |
   | Identificador do cliente | o que o Google deu |
   | Segredo do cliente | o que o Google deu |
   | Escopos | `openid email profile` |
   | Domínios autorizados | `example.com` |

5. Digite a senha do painel e salve. Saia, e a tela de login passa a ter um botão
   **Entrar com accounts.google.com** ao lado do formulário de senha.

O mesmo formato serve para qualquer provedor que publique um documento de descoberta: Microsoft Entra
ID, Okta, Authentik, Keycloak. Só o emissor muda; o Entra ID, por exemplo, usa
`https://login.microsoftonline.com/<your tenant>/v2.0`.

### O segredo nunca volta para a tela

O segredo do cliente é gravado num arquivo com modo `0600` dentro do `DATA_DIR`, ao lado da credencial
de recuperação. Ele nunca é guardado no banco de preferências, nunca vai para o log, nunca entra numa
página.

A tela de configuração mostra `••••••••` e um campo para substituí-lo. **Salvar com esse campo vazio
mantém o segredo que já existe**: o campo começa vazio a cada visita justamente porque nunca mostra o
valor guardado, e apagar o segredo por esse motivo desligaria a entrada federada em silêncio.

Você também pode defini-lo no ambiente, como `OIDC_CLIENT_SECRET`. O ambiente vence o arquivo, e
quando isso acontece a tela mostra o campo travado, do mesmo jeito que `DASHBOARD_PASSWORD` já se
comporta.

---

## SAML 2.0

O painel usa o extra `saml` do Python. Construa o contêiner com o extra a partir da raiz do
repositório.

```bash
docker build --build-arg ENABLE_SAML=1 -t litellmrtksync:saml .
```

No Compose, defina `image: litellmrtksync:saml` no serviço do sincronizador. A imagem padrão oferece
OIDC.

O [exemplo Keycloak em Docker](https://github.com/pathbit/9RTKSync/blob/main/examples/saml-keycloak/README.pt-BR.md) registra os três painéis de teste. Nesse exemplo, o descritor do realm está em `http://localhost:19557/realms/rtksync-lab/protocol/saml/descriptor`.

No Keycloak, crie um cliente SAML com o entity ID do painel em `/sso/saml/metadata` e o endpoint POST em `/sso/saml/acs`. Habilite a assinatura da resposta e da asserção, use um NameID no formato e-mail e deixe a asserção sem criptografia. Desative **Client signature required** nesse cliente. O painel envia uma requisição HTTP-Redirect. Copie do descritor do realm o entity ID do IdP, a URL de SSO HTTP-Redirect e o certificado de assinatura. Informe-os no painel junto com a URL base dele e a lista de e-mails ou domínios autorizados. Operadores autenticados podem baixar os metadados do SP.

---

## Quando o provedor de identidade cai

Quatro caminhos de volta, independentes, na ordem em que você deve tentar:

1. **O formulário local fica enquanto o Login local estiver ligado.** Usuário e senha funcionam com o
   provedor vivo ou morto.
2. **A credencial de recuperação continua valendo** depois que uma senha é definida; veja
   [Autenticação](Authentication-pt-BR.md). No formulário ela também precisa do **Login local** ligado;
   por Basic Auth ela sempre funciona.
3. **`SSO_DISABLED=1` no ambiente** vence o banco sem tocar nele. Recrie o contêiner com a variável, e
   a tela de login volta a ser o formulário simples.
4. **A porta que não é HTML continua aberta.** `curl`, cron e monitoramento usam Basic Auth e nunca
   passam pela entrada federada. Com o **Login local** desligado, ela aceita somente a credencial de
   recuperação.

```bash
docker compose -f docker-compose.example.yml up -d --force-recreate litellmrtk-sync
```

---

## O que é conferido antes de emitir uma sessão

Nesta ordem, parando na primeira falha, e sempre com a mesma mensagem genérica na tela; distinguir
"state errado" de "endereço fora da lista" diz ao atacante até onde ele chegou:

1. um limite próprio por endereço, do mesmo tamanho do do formulário de login, respondendo **429** com
   `Retry-After`;
2. o cookie assinado identifica uma entrada pendente por meio de um identificador aleatório
   de uso único. O painel guarda o verificador PKCE, o `state` e o `nonce` em memória por até dez minutos.
3. o painel compara em tempo constante o `state` da consulta com o valor armazenado.
4. o código é trocado no endpoint de tokens com prova de troca de chave, sempre S256;
5. o token de identidade diz vir do emissor configurado, carrega a nossa audiência, está dentro da
   janela de validade e repete o número de uso único que enviamos;
6. o endpoint de informações do usuário confirma o mesmo sujeito, e que o endereço foi verificado;
7. o endereço está na lista de autorizados.

Só então o painel emite **o mesmo cookie assinado que o formulário de senha emite**: não existe um
segundo tipo de sessão. A página de chegada é uma página simples com atualização para `/`; nenhum
parâmetro vindo do provedor vira destino. A lista de autorizados é lida de novo a cada requisição: tirar
uma pessoa dela, ou desligar a entrada federada, encerra na hora a sessão aberta dessa pessoa. A sessão
é emitida para `sso:<e-mail>`, e um nome de usuário local nesse formato é recusado ao salvar as
credenciais do painel.

| Rota | Sessão | Para que serve |
| --- | --- | --- |
| `/sso/oidc/start` | pública | manda o navegador ao provedor |
| `/sso/oidc/callback` | pública | o provedor manda o navegador de volta |
| `/sso/saml/start` | pública | o mesmo, para SAML |
| `/sso/saml/acs` | pública | onde o provedor entrega a asserção |
| `/sso/saml/metadata` | exigida | descrição do serviço, baixada com login feito |
| `/actions/sso` (POST) | exigida, mais a senha local | grava a configuração |

As quatro rotas públicas são públicas porque a ida e volta ao provedor acontece antes de existir uma
sessão; criar uma é justamente para o que elas servem. Mesmo assim, respondem 404 enquanto o acesso
federado está desligado, e uma página de outro site que embute uma delas recebe **403**, sem nada
contado.

---

## Fora de escopo, declarado

- **Logout federado.** Sair encerra apenas a sessão do painel. A sessão no provedor continua aberta,
  então o próximo clique no botão de entrada volta direto, sem perguntar. Isso é comportamento, não
  defeito.
- **Asserções SAML criptografadas.** O painel não guarda chave privada para decifrá-las.
- **Requisições de autenticação assinadas** ao provedor: quase nenhum provedor exige, e uma custaria
  mais uma chave privada para guardar.
