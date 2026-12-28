"""Nada do painel responde sem login, exceto o que precisa ser público.

O painel lê o banco do gateway e mostra a saúde das credenciais. Uma rota que
escape da exigência de sessão entrega isso a quem chegar — e o jeito de uma rota
escapar não é alguém decidir abri-la, é alguém acrescentar uma rota nova e
esquecer de protegê-la. Por isso esta guarda enumera o despacho do servidor e
cobra o inverso: toda rota é fechada, menos as quatro que têm motivo declarado.

As quatro públicas, e por quê:

- `/healthz`     o healthcheck do Docker roda sem credencial nenhuma;
- `/login`       exigir sessão para exibir o formulário que cria a sessão é um
                 círculo fechado;
- `/robots.txt`  um rastreador não tem como autenticar, e a regra só serve se
                 ele conseguir lê-la;
- `/credenciais-atualizadas`  é servida no instante seguinte à troca de senha,
                 quando o navegador ainda guarda a anterior; exigir a nova ali
                 daria um 401 cru logo depois de a troca ter dado certo.

E as quatro do acesso federado, acrescentadas com o motivo declarado:

- `/sso/oidc/iniciar` e `/sso/oidc/callback`, `/sso/saml/iniciar` e
  `/sso/saml/acs`: a ida ao provedor de identidade e a volta dele acontecem sem
  sessão — é a sessão que elas existem para criar. Quem chama `/callback` e o
  `/acs` é o provedor, que não tem cookie nosso para apresentar.

  Elas não ficam abertas por isso: as quatro passam pelo MESMO teto por endereço
  do formulário de login (`protecao.registra_tentativa`, 429 com `Retry-After`),
  e nenhuma delas responde nada enquanto não houver provedor configurado E
  ligado — sem configuração, `rota_existe` as trata como inexistentes e o
  servidor devolve 404 pelo mesmo caminho de qualquer rota que nunca existiu.

  `/sso/saml/metadata` NÃO está aqui de propósito: ela é servida depois do
  `require_auth()`. O operador baixa a descrição do serviço já autenticado, e
  não há pressa nenhuma em publicá-la — cada rota pública a mais é superfície a
  mais.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SERVER_SOURCE = ROOT / "src" / "litellm_rtksync" / "web.py"

PUBLIC_ROUTES = {
    "/healthz", "/login", "/robots.txt", "/credentials-updated",
    # Acesso federado: a ida ao provedor e a volta dele. Ver o motivo por
    # extenso no topo do arquivo.
    "/sso/oidc/start", "/sso/oidc/callback", "/sso/saml/start",
}

# Rotas citadas no despacho: `route == "/x"`, `path == "/x"`, startswith("/x")
ROUTE = re.compile(r'(?:route|path|request_path)\s*==\s*"(/[a-z0-9/_-]*)"')
ROUTE_PREFIX = re.compile(r'startswith\(\s*"(/[a-z0-9/_-]+)"')


class NothingAnswersWithoutLogin(unittest.TestCase):
    def setUp(self):
        self.source = SERVER_SOURCE.read_text(encoding="utf-8")

    def test_every_public_route_is_declared_here(self):
        """Uma rota nova servida antes do require_auth tem de passar por aqui."""
        # Trecho entre o início do do_GET e a primeira exigência de sessão: é
        # exatamente o que o servidor entrega sem olhar credencial.
        start = self.source.find("def do_GET")
        end = self.source.find("require_auth()", start)
        self.assertGreater(end, start, "não achei a exigência de sessão no do_GET")
        before_login = self.source[start:end]

        served = set(ROUTE.findall(before_login))
        unlisted = served - PUBLIC_ROUTES
        self.assertEqual(
            unlisted,
            set(),
            "estas rotas são servidas ANTES de exigir sessão e não estão na lista "
            f"de públicas: {sorted(unlisted)} -- se a rota deve mesmo ser "
            "pública, acrescente-a à lista COM o motivo; se não, mova-a para "
            "depois do require_auth",
        )

    def test_post_also_requires_a_session(self):
        """O POST muda estado: escapar da sessão ali é pior que no GET."""
        start = self.source.find("def do_POST")
        end = self.source.find("require_auth()", start)
        self.assertGreater(end, start, "o do_POST precisa exigir sessão")
        before_check = self.source[start:end]
        served = set(ROUTE.findall(before_check))
        # /login e /logout são os únicos POST sem sessão: um a cria, o outro a
        # destrói, e exigir sessão para sair é prender quem quer ir embora.
        #
        # `/sso/saml/acs` entra ao lado deles porque quem o dispara é o PROVEDOR
        # de identidade, de outra origem e ainda sem sessão — é este POST que
        # cria a sessão. Ele também não passa pela guarda de mesma origem, e não
        # precisa: a autenticidade vem da assinatura XML e do `InResponseTo`
        # conferido contra o conjunto de pendentes do servidor, não do cabeçalho
        # `Origin`. O corpo continua sendo lido DENTRO do handler, nunca no
        # despacho — é o que o teste seguinte cobra.
        outside = served - {"/login", "/logout", "/sso/saml/acs"}
        self.assertEqual(
            outside,
            set(),
            f"POST sem exigir sessão: {sorted(outside)}",
        )

    def test_session_is_required_before_the_body_is_read(self):
        """Ler o corpo antes de autenticar aceita carga de quem não entrou."""
        start = self.source.find("def do_POST")
        snippet = self.source[start : start + 2000]
        pos_auth = snippet.find("require_auth()")
        body_position = snippet.find("Content-Length")
        if body_position >= 0:
            self.assertLess(
                pos_auth,
                body_position,
                "o corpo do POST é lido antes de a sessão ser exigida",
            )


if __name__ == "__main__":
    unittest.main()
