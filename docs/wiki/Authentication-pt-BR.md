# Autenticação

[English](Authentication.md) | Português (Brasil) | [Español](Authentication-es.md)

O navegador entra em `/login` e recebe um cookie de sessão válido por 8 horas, ou até sair, o que
encerra a sessão no servidor; um cliente que não pede HTML (`curl`, monitoramento) usa HTTP Basic
Auth com as mesmas credenciais. `/healthz`, `/robots.txt`, a própria tela de login e as rotas de
login único não precisam de nenhum dos dois. **Não existe senha de fábrica**: um padrão fixo
embutido numa imagem é, por definição, uma credencial pública, e a primeira pessoa que ler o README
a conhece.

---

## Dois modos, e em qual você está

### Modo ambiente — `DASHBOARD_PASSWORD` está definida

O ambiente é a fonte da verdade. A senha é o que a variável disser, a cada subida.

Trocá-la na tela é **recusado**, com um aviso explícito: *As credenciais deste painel são
gerenciadas fora dele. Altere-as onde o serviço é configurado e reinicie-o.* Aceitar a troca seria
pior do que recusá-la: o painel pareceria obedecer e depois voltaria atrás na próxima recriação,
deixando o operador convencido de uma senha que não funciona.

Para trocar: edite o ambiente e recrie o contêiner.

```bash
docker compose -f docker-compose.example.yml up -d --force-recreate litellmrtk-sync
```

### Modo armazenado — `DASHBOARD_PASSWORD` está vazia

A senha vive no armazenamento do próprio painel, dentro do `DATA_DIR`, e é na tela que você a troca.
Esse é o modo que deixa cada implantação ter a sua senha sem editar infraestrutura.

---

## Primeiro acesso: a credencial de recuperação

Na primeira subida no modo armazenado, ninguém definiu senha ainda. O painel gera uma **credencial
de recuperação** e a grava em `.dashboard_recovery` dentro do diretório de dados, com modo `0600`.

O log registra **o arquivo, nunca o valor**:

```
[AUTH] Recovery credential generated for user 'admin'. Read it with: docker exec <container> cat /app/data/.dashboard_recovery  (or set your own with DASHBOARD_RECOVERY_HASH)
```

Essa distinção é o ponto. Linhas de log são enviadas a agregadores, coladas em chamados e lidas por
pessoas que não deveriam ter a credencial.

Quando o diretório de dados não pode ser escrito (um volume de outro usuário, uma montagem somente
leitura), a mesma linha diz que a credencial não pôde ser salva nesse arquivo: ela então vale só até
o processo terminar e não pode ser lida. Aponte `DATA_DIR` para uma pasta em que o processo consiga
escrever, ou fixe o seu próprio valor com `DASHBOARD_RECOVERY_HASH`.

Leia a credencial, entre como `admin` com ela e defina a sua senha na tela.

Trocar a senha pede a atual. Uma sessão aberta com a credencial de recuperação pede só a nova: é o
caminho de volta depois de esquecer a senha.

```bash
docker exec litellmrtk-sync cat /app/data/.dashboard_recovery
```

### Ela continua funcionando depois que você define uma senha

A credencial de recuperação é de **emergência**: continua válida depois que uma senha normal é
definida. Isso é proposital: uma credencial de emergência que expira quando você define uma senha é
inútil justamente quando se precisa dela, que é quando se esqueceu a senha.

Mantenha o diretório de dados tão privado quanto qualquer outro cofre de segredos. Quem consegue ler
esse arquivo consegue entrar no painel.

### Informando a sua

`DASHBOARD_RECOVERY_HASH` define a credencial de recuperação você mesmo, para que ela nunca precise
ser gerada na máquina. O valor é comparado diretamente com o que se digita no login: ele é a
credencial, não um hash dela, então mantenha-o em segredo. É útil quando o diretório de dados é
compartilhado ou reconstruído com frequência. O compose de exemplo o repassa a partir do `.env`.

---

## Política de senha

Uma senha nova precisa ter **de 8 a 20 caracteres**, com uma letra maiúscula, uma minúscula, um
número e um caractere especial. Qualquer outra é recusada e a senha anterior continua valendo: a
troca simplesmente não acontece, em vez de deixar o painel num estado em que ninguém consegue entrar.

As senhas são gravadas com hash (PBKDF2-SHA256), nunca em texto puro.

---

## O que nunca é exposto

- A **master key** do proxy: é lida do ambiente e usada para chamar a API administrativa. Nunca
  aparece numa página, numa linha de log ou numa resposta JSON.
- **Chaves virtuais**: mostradas pelo apelido quando existe um, mascaradas até os seis últimos
  caracteres quando não existe.
- A **senha do painel**: não aparece no corpo do `401`, nem num banner, nem no `--help`.

O `401` que os scripts recebem leva os mesmos cabeçalhos de segurança de qualquer outra resposta, e
não diz nada sobre quais credenciais existem.

---

## Requisições de outra origem

Um `POST` vindo de outra origem é recusado, então uma página de outro site, ou de outra porta do
mesmo host, não consegue disparar uma ação no seu painel com a sua sessão. Um script que reaproveita
o cookie de sessão de `/login` precisa enviar `Origin`; com Basic Auth não precisa de nada.
