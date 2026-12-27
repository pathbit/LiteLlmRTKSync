"""Toda variável que um compose exige precisa existir no .env.example.

O fluxo documentado é `cp .env.example .env`, preencher e subir. Se o compose
usa uma variável que o exemplo não menciona, esse fluxo produz um `.env`
incompleto: ou a stack recusa subir com `variable is not set`, ou — pior — sobe
com um default silencioso que ninguém escolheu.

Foi exatamente o que aconteceu com o painel: o compose de teste não passava
`DASHBOARD_PASSWORD`, e não havia como definir a senha pelo `.env`.
"""

import os
import re
import unittest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ${VAR}, ${VAR:-default}, ${VAR:?mensagem}
RX_USO = re.compile(r"\$\{([A-Z][A-Z0-9_]*)[:}?-]")
RX_DECLARA = re.compile(r"^\s*#?\s*([A-Z][A-Z0-9_]*)=", re.M)


def composes():
    for nome in os.listdir(RAIZ):
        if nome.startswith("docker-compose") and nome.endswith((".yml", ".yaml")):
            yield os.path.join(RAIZ, nome)


def declaradas_no_exemplo():
    caminho = os.path.join(RAIZ, ".env.example")
    with open(caminho, encoding="utf-8") as f:
        return set(RX_DECLARA.findall(f.read()))


class TestExemploCobreOsComposes(unittest.TestCase):
    def test_every_variable_a_compose_needs_exists_in_the_example(self):
        declaradas = declaradas_no_exemplo()
        faltando = {}
        for c in composes():
            with open(c, encoding="utf-8") as f:
                usadas = set(RX_USO.findall(f.read()))
            ausentes = sorted(usadas - declaradas - {"HOME", "PWD", "USER"})
            if ausentes:
                faltando[os.path.basename(c)] = ausentes
        self.assertEqual(
            faltando,
            {},
            "variáveis exigidas por um compose e ausentes do .env.example: " + str(faltando),
        )

    def test_the_panel_credentials_are_offered_by_the_example(self):
        # O caminho de entrada no painel tem de estar no exemplo, senão quem
        # copia o arquivo não descobre que essas variáveis existem.
        declaradas = declaradas_no_exemplo()
        for v in ("DASHBOARD_USER", "DASHBOARD_PASSWORD"):
            self.assertIn(v, declaradas, f"{v} precisa aparecer no .env.example")


class TestRecoveryCredential(unittest.TestCase):
    def test_the_example_forwards_it(self):
        with open(os.path.join(RAIZ, "docker-compose.example.yml"), encoding="utf-8") as f:
            self.assertIn("- DASHBOARD_RECOVERY_HASH=${DASHBOARD_RECOVERY_HASH:-}", f.read())


class TestHeadroomImage(unittest.TestCase):
    def test_the_example_pins_the_measured_headroom_release(self):
        with open(os.path.join(RAIZ, "docker-compose.example.yml"), encoding="utf-8") as f:
            self.assertIn("image: ghcr.io/headroomlabs-ai/headroom:0.46.0", f.read())


class TestLinhasSemEfeito(unittest.TestCase):
    def test_the_composes_do_not_set_what_9router_ignores(self):
        # No 9Router 0.6.5 estas duas variaveis nao mudam resposta nenhuma, e
        # "=false" se le como login e chave desligados.
        for c in composes():
            with open(c, encoding="utf-8") as f:
                texto = f.read()
            self.assertNotRegex(texto, r"(?m)^\s*- REQUIRE_(LOGIN|API_KEY)=", os.path.basename(c))


    def test_the_bundled_router_is_the_measured_version(self):
        with open(os.path.join(RAIZ, "docker-compose.example.yml"), encoding="utf-8") as f:
            self.assertEqual(re.findall(r"image: (decolua/9router\S*)", f.read()), ["decolua/9router:0.6.5"])


class TestOsPerfisDeAcessoRemoto(unittest.TestCase):
    def _textos(self):
        for c in composes():
            with open(c, encoding="utf-8") as f:
                yield os.path.basename(c), f.read()

    def test_the_tunnel_token_is_not_on_the_command_line(self):
        for nome, texto in self._textos():
            self.assertNotIn("--token", texto, nome)
            if "cloudflare/cloudflared" in texto:
                self.assertIn("- TUNNEL_TOKEN=${TUNNEL_TOKEN:-}", texto, nome)

    def test_a_tailnet_serve_config_comes_with_its_file(self):
        # O containerboot encerra se a pasta do TS_SERVE_CONFIG nao existir.
        for nome, texto in self._textos():
            if re.search(r"(?m)^\s*- TS_SERVE_CONFIG=", texto):
                self.assertRegex(texto, r"(?m)^\s*- [^#\n]*:/config(/|:|$)", nome)


class TestPerfilHeadroom(unittest.TestCase):
    """Medido no headroom v0.46.0: a imagem ignora UPSTREAM_URL e PORT."""

    def test_the_service_gets_the_variables_the_image_reads(self):
        with open(os.path.join(RAIZ, "docker-compose.example.yml"), encoding="utf-8") as f:
            texto = f.read()
        servico = re.search(r"(?ms)^  [\w-]*-headroom:\n(.*?)(?=^\S|^  [\w-]+:\n|\Z)", texto).group(1)
        for linha in (
            # Sem isto a imagem só escuta no próprio loopback; a escuta aberta é
            # aceitável porque o host a publica só em 127.0.0.1.
            "- HEADROOM_HOST=0.0.0.0",
            "- HEADROOM_ALLOW_UNAUTHENTICATED_BIND=1",
            '- "127.0.0.1:8787:8787"',
            # Sem estas o tráfego vai direto aos fornecedores.
            "- OPENAI_TARGET_API_URL=http://litellmrtk-router:4000",
            "- ANTHROPIC_TARGET_API_URL=http://litellmrtk-router:4000",
            "- HEADROOM_BEACON=off",
        ):
            self.assertIn(linha, servico)
        self.assertNotIn("UPSTREAM_URL", servico)


if __name__ == "__main__":
    unittest.main()
