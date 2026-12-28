"""Quem consegue o quê no painel, medido por HTTP num servidor de verdade.

Senha atual para trocar a senha, origem do pedido, sessão encerrada no "Sair",
porta Basic com o login local desligado, endereço do visitante atrás de um
proxy, nomes a que o painel atende, teto de conexões, prazo do pedido e o que
as páginas deixam o navegador executar.
"""

import base64
import hashlib
import http.client
import importlib
import json
import logging
import os
import re
import select
import socket
import stat
import tempfile
import threading
import time
import unittest.mock
from html.parser import HTMLParser
from urllib.parse import urlencode, urlsplit

from litellm_rtksync import config, logs, prefs, protecao, sessao, sso, web

SENHA = "Senha-Certa-9!"
NOVA = "Outra-Senha-7#"
# O LiteLlmRTKSync tem outro arranque e não tem a rota JSON de troca de senha.
ARRANQUE_PROPRIO = hasattr(web, "start_web")
TEM_ROTA_JSON = hasattr(web.DashboardHandler, "handle_change_password")


def modulo(nome: str):
    """Módulo do mesmo pacote, buscado só no teste que o usa."""
    return importlib.import_module(f"{web.__package__}.{nome}")


def basic(usuario: str, senha: str) -> dict:
    par = base64.b64encode(f"{usuario}:{senha}".encode("utf-8")).decode("ascii")
    return {"Authorization": f"Basic {par}"}


class _Painel(unittest.TestCase):
    """Um painel de verdade, numa porta efêmera, com conta local e credencial de recuperação."""

    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.pasta = pasta.name
        ambiente = unittest.mock.patch.dict(os.environ, {"DATA_DIR": self.pasta, "OIDC_CLIENT_SECRET": "segredo"})
        ambiente.start()
        self.addCleanup(ambiente.stop)
        for nome in ("SSO_DISABLED", "TRUSTED_PROXIES", "ALLOWED_HOSTS"):
            os.environ.pop(nome, None)
        # A espera que cresce é de outro teste; aqui ela só atrasaria.
        sem_espera = unittest.mock.patch.object(protecao, "ESPERA_INICIAL_EM_SEGUNDOS", 0)
        sem_espera.start()
        self.addCleanup(sem_espera.stop)
        self.esquece_tentativas()
        self.addCleanup(self.esquece_tentativas)
        self.servidor = None
        self.addCleanup(self.desliga)
        self.liga()

    def esquece_tentativas(self):
        with protecao._trava:
            protecao._tentativas.clear()
            protecao._falhas.clear()

    def liga(self, **extras):
        self.desliga()
        if ARRANQUE_PROPRIO:
            self.settings = config.Settings(
                data_dir=self.pasta, web_host="127.0.0.1", web_port=0, validate_credentials=False,
                cron_enabled=False, **extras
            )
        else:
            self.settings = config.Settings(
                db_path=os.path.join(self.pasta, "data.sqlite"), web_host="127.0.0.1", web_port=0, **extras
            )
        self.assertTrue(self.settings.update_auth_credentials("operador", SENHA))
        self.recuperacao = self.settings.ensure_recovery_hash()[0]
        if ARRANQUE_PROPRIO:
            self.servidor = web.start_web(self.settings, None)
        else:
            self.servidor = web.start_web_server("127.0.0.1", 0, self.settings.db_path, settings=self.settings)
        self.porta = self.servidor.server_port

    def desliga(self):
        if self.servidor is None:
            return
        agendador = getattr(self.servidor, "cron_scheduler", None)
        if agendador is not None:
            agendador.stop()
        self.servidor.shutdown()
        self.servidor.server_close()
        self.servidor = None
        web.DashboardHandler.settings = None

    def liga_sso(self, senha_local: bool = True):
        self.assertTrue(sso.gravar(self.settings.get_prefs_path(), {
            sso.CHAVE_PROVEDOR: "oidc",
            sso.CHAVE_OIDC_HABILITADO: "1",
            sso.CHAVE_SENHA_HABILITADA: "1" if senha_local else "0",
            sso.CHAVE_BASE_URL: "https://painel.publico.exemplo",
            sso.CHAVE_OIDC_ISSUER: "https://idp.exemplo",
            sso.CHAVE_OIDC_CLIENT_ID: "painel",
            sso.CHAVE_EMAILS: "fica@empresa.exemplo",
        }))

    def pede(self, metodo, rota, corpo=None, cabecalhos=None):
        conexao = http.client.HTTPConnection("127.0.0.1", self.porta, timeout=30)
        try:
            conexao.request(metodo, rota, body=corpo, headers=cabecalhos or {})
            resposta = conexao.getresponse()
            return resposta.status, resposta.headers, resposta.read().decode("utf-8", "replace")
        finally:
            conexao.close()

    def navegador(self, cookie: str = "") -> dict:
        """O que um navegador manda num formulário da própria página."""
        cabecalhos = {
            "Origin": f"http://127.0.0.1:{self.porta}",
            "Content-Type": "application/x-www-form-urlencoded",
        }
        if cookie:
            cabecalhos["Cookie"] = cookie
        return cabecalhos

    def entra(self, usuario: str, senha: str, **extras):
        """(status, cookie) do formulário de entrada."""
        status, cabecalhos, _ = self.pede(
            "POST", "/login", urlencode({"usuario": usuario, "senha": senha}), dict(self.navegador(), **extras)
        )
        return status, (cabecalhos.get("Set-Cookie") or "").split(";")[0]

    def sessao(self, usuario: str = "operador", senha: str = SENHA) -> str:
        status, cookie = self.entra(usuario, senha)
        self.assertEqual(status, 302)
        return cookie

    def troca(self, cabecalhos: dict, senha_atual=None):
        campos = {"user": "operador", "password": NOVA}
        if senha_atual is not None:
            campos["senha_atual"] = senha_atual
        status, resposta, _ = self.pede("POST", "/acoes/credenciais", urlencode(campos), cabecalhos)
        return status, resposta.get("Location", "")

    def senha_em_vigor(self) -> str:
        for senha in (SENHA, NOVA):
            if self.settings.verify_credentials("operador", senha):
                return senha
        return ""


class TestSenhaAtual(_Painel):
    def test_sessao_local_so_troca_com_a_senha_atual(self):
        cookie = self.sessao()
        for senha_atual in (None, "", "Senha-Errada-1!"):
            with self.subTest(senha_atual=senha_atual):
                status, destino = self.troca(self.navegador(cookie), senha_atual)
                self.assertEqual(status, 303)
                self.assertIn("tom=danger", destino)
                self.assertEqual(self.senha_em_vigor(), SENHA)
        self.assertEqual(self.troca(self.navegador(cookie), SENHA), (303, "/credenciais-atualizadas"))
        self.assertEqual(self.senha_em_vigor(), NOVA)

    def test_sessao_de_recuperacao_so_pede_a_senha_nova(self):
        cookie = self.sessao("admin", self.recuperacao)
        self.assertEqual(self.troca(self.navegador(cookie)), (303, "/credenciais-atualizadas"))
        self.assertEqual(self.senha_em_vigor(), NOVA)

    def test_sessao_federada_usa_a_senha_local_do_painel(self):
        self.liga_sso()
        cabecalhos = self.navegador(f"{sessao.NOME_DO_COOKIE}={sessao.emitir('sso:fica@empresa.exemplo')}")
        self.troca(cabecalhos)
        self.assertEqual(self.senha_em_vigor(), SENHA)
        self.assertEqual(self.troca(cabecalhos, SENHA), (303, "/credenciais-atualizadas"))
        self.assertEqual(self.senha_em_vigor(), NOVA)

    def test_o_cookie_nao_se_declara_de_recuperacao(self):
        nome, _, valor = self.sessao().partition("=")
        codificada, assinatura = valor.rsplit(".", 1)
        carga = base64.urlsafe_b64decode(codificada).decode()
        forjada = carga.replace("|-|", "|r|")
        self.assertNotEqual(forjada, carga)
        forjado = base64.urlsafe_b64encode(forjada.encode()).decode()
        status, destino = self.troca(self.navegador(f"{nome}={forjado}.{assinatura}"))
        self.assertEqual(status, 401)
        self.assertEqual(self.senha_em_vigor(), SENHA)

    def test_o_campo_so_aparece_para_quem_precisa_dele(self):
        for usuario, senha, aparece in (("operador", SENHA, True), ("admin", self.recuperacao, False)):
            with self.subTest(usuario=usuario):
                status, _, pagina = self.pede("GET", "/", cabecalhos={"Cookie": self.sessao(usuario, senha)})
                self.assertEqual(status, 200)
                self.assertIn('name="password"', pagina)
                # `id`, não `name`: o formulário do SSO tem um campo de mesmo nome.
                self.assertEqual('id="senhaAtual"' in pagina, aparece)

    def test_errar_a_senha_atual_gasta_o_teto(self):
        cookie = self.sessao()
        for _ in range(protecao.TENTATIVAS_POR_JANELA):
            self.troca(self.navegador(cookie), "Senha-Errada-1!")
        status, _ = self.troca(self.navegador(cookie), SENHA)
        self.assertEqual(status, 429)
        self.assertEqual(self.senha_em_vigor(), SENHA)

    @unittest.skipUnless(TEM_ROTA_JSON, "este painel não tem /api/change-password")
    def test_a_rota_json_pede_a_senha_atual(self):
        cabecalhos = dict(self.navegador(self.sessao()), **{"Content-Type": "application/json"})
        for atual, esperado in ((None, 403), ("Senha-Errada-1!", 403), (SENHA, 200)):
            with self.subTest(atual=atual):
                corpo = {"newUser": "operador", "newPassword": NOVA}
                if atual:
                    corpo["currentPassword"] = atual
                status, _, texto = self.pede("POST", "/api/change-password", json.dumps(corpo), cabecalhos)
                self.assertEqual(status, esperado, texto)
                self.assertEqual(json.loads(texto)["success"], esperado == 200)
        self.assertEqual(self.senha_em_vigor(), NOVA)

    def test_a_json_body_that_is_not_an_object_still_gets_an_answer(self):
        cabecalhos = dict(self.navegador(self.sessao()), **{"Content-Type": "application/json"})
        rotas = ["/api/sso/test-oidc", "/api/sso/test-saml"]
        rotas += ["/api/change-password"] if TEM_ROTA_JSON else []
        for rota in rotas:
            for corpo in ("[1]", "null"):
                with self.subTest(rota=rota, corpo=corpo):
                    status, _, texto = self.pede("POST", rota, corpo, cabecalhos)
                    self.assertIn(status, (200, 500))
                    self.assertIsInstance(json.loads(texto), dict)
        self.assertEqual(self.senha_em_vigor(), SENHA)

    def test_por_basic_a_credencial_do_pedido_ja_e_a_prova(self):
        cabecalhos = dict(basic("operador", SENHA), **{"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(self.troca(cabecalhos), (303, "/credenciais-atualizadas"))


class TestOrigemDoPedido(_Painel):
    def test_origin_nulo_ou_ausente_nao_passa_com_cookie(self):
        cookie = self.sessao()
        formulario = {"Cookie": cookie, "Content-Type": "application/x-www-form-urlencoded"}
        for extra in ({"Origin": "null"}, {}):
            with self.subTest(extra=extra):
                status, destino = self.troca(dict(formulario, **extra), SENHA)
                self.assertEqual(status, 303)
                self.assertIn("tom=danger", destino)
                self.assertEqual(self.senha_em_vigor(), SENHA)

    def test_a_propria_pagina_manda_a_origem(self):
        _, cabecalhos, _ = self.pede("GET", "/login")
        self.assertEqual(cabecalhos["Referrer-Policy"], "same-origin")

    def test_entrada_disparada_por_outro_site_e_recusada_sem_gastar_o_teto(self):
        for extra in ({"Origin": "https://outro.exemplo"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}):
            cabecalhos = dict({"Content-Type": "application/x-www-form-urlencoded"}, **extra)
            for _ in range(protecao.TENTATIVAS_POR_JANELA + 1):
                status = self.pede("POST", "/login", "usuario=x&senha=y", cabecalhos)[0]
                self.assertEqual(status, 403, extra)
        self.assertEqual(self.entra("operador", SENHA)[0], 302)


class TestSair(_Painel):
    def test_o_cookie_antigo_nao_volta_a_entrar(self):
        primeira, segunda = self.sessao(), self.sessao()
        self.assertEqual(self.pede("POST", "/logout", "", self.navegador(primeira))[0], 302)
        self.assertEqual(self.pede("GET", "/api/status", cabecalhos={"Cookie": primeira})[0], 401)
        self.assertEqual(self.pede("GET", "/api/status", cabecalhos={"Cookie": segunda})[0], 200)

    def test_um_cookie_que_nao_vale_nao_ocupa_a_lista(self):
        antes = len(sessao._encerradas)
        for valor in ("x.y", sessao.emitir("operador", agora=0)):
            self.pede("POST", "/logout", "", {"Cookie": f"{sessao.NOME_DO_COOKIE}={valor}"})
        self.assertEqual(len(sessao._encerradas), antes)


class TestPortaBasicComLoginLocalDesligado(_Painel):
    def status(self, usuario, senha) -> int:
        return self.pede("GET", "/api/status", cabecalhos=basic(usuario, senha))[0]

    def test_so_a_recuperacao_entra(self):
        self.assertEqual(self.status("operador", SENHA), 200)
        self.liga_sso(senha_local=False)
        self.assertEqual(self.status("operador", SENHA), 401)
        self.assertEqual(self.status("admin", self.recuperacao), 200)


class TestDuasPortasEDesafio(_Painel):
    def basic_status(self, senha: str) -> int:
        return self.pede("GET", "/api/status", cabecalhos=basic("operador", senha))[0]

    def test_um_script_com_a_senha_velha_nao_tranca_o_formulario(self):
        for _ in range(protecao.TENTATIVAS_POR_JANELA + 1):
            self.basic_status("Senha-Errada-1!")
        self.assertEqual(self.basic_status(SENHA), 429)
        self.assertEqual(self.entra("operador", SENHA)[0], 302)

    def test_o_formulario_trancado_nao_derruba_o_monitoramento(self):
        for _ in range(protecao.TENTATIVAS_POR_JANELA + 1):
            self.entra("operador", "Senha-Errada-1!")
        self.assertEqual(self.entra("operador", SENHA)[0], 429)
        self.assertEqual(self.basic_status(SENHA), 200)

    def test_abrir_a_tela_muitas_vezes_nao_derruba_o_desafio_de_ninguem(self):
        for _ in range(protecao.FALHAS_ATE_DESAFIO):
            self.entra("operador", "Senha-Errada-1!")
        desafio = re.search(r'name="desafio" value="([^"]+)"', self.pede("GET", "/login")[2]).group(1)
        for _ in range(60):
            self.pede("GET", "/login")
        detalhes = protecao.detalhes_do_desafio(desafio)
        self.assertIsNotNone(detalhes)
        campos = {"usuario": "operador", "senha": SENHA, "desafio": desafio, "resposta": detalhes["alvo"]}
        self.assertEqual(self.pede("POST", "/login", urlencode(campos), self.navegador())[0], 302)


class TestAtrasDeUmProxy(_Painel):
    def tranca(self, visitante: str) -> None:
        for _ in range(protecao.TENTATIVAS_POR_JANELA + 1):
            self.entra("operador", "Senha-Errada-1!", **{"X-Forwarded-For": visitante})

    def test_sem_proxy_listado_o_cabecalho_nao_vale(self):
        self.tranca("203.0.113.1")
        self.assertEqual(self.entra("operador", SENHA, **{"X-Forwarded-For": "203.0.113.2"})[0], 429)

    def test_com_o_proxy_listado_cada_visitante_tem_a_sua_janela(self):
        self.liga(trusted_proxies=modulo("fronteira").le_proxies_confiaveis("127.0.0.1"))
        self.tranca("203.0.113.1")
        self.assertEqual(self.entra("operador", SENHA, **{"X-Forwarded-For": "203.0.113.2"})[0], 302)
        # O que o visitante escreve à esquerda não muda quem ele é.
        forjado = {"X-Forwarded-For": "203.0.113.9, 203.0.113.1"}
        self.assertEqual(self.entra("operador", SENHA, **forjado)[0], 429)

    def test_o_endereco_que_conta(self):
        fronteira = modulo("fronteira")
        proxies = fronteira.le_proxies_confiaveis("10.0.0.0/8, 127.0.0.1")
        for par, encaminhados, esperado in (
            ("198.51.100.7", ["203.0.113.1"], "198.51.100.7"),  # par não listado
            ("127.0.0.1", ["203.0.113.1"], "203.0.113.1"),
            ("10.1.2.3", ["6.6.6.6, 203.0.113.1, 10.9.9.9"], "203.0.113.1"),
            ("10.1.2.3", ["203.0.113.1", "10.9.9.9"], "203.0.113.1"),
            ("::ffff:127.0.0.1", ["203.0.113.1"], "203.0.113.1"),
            ("127.0.0.1", ["203.0.113.1, lixo"], "127.0.0.1"),
            ("127.0.0.1", ["203.0.113.1:4000"], "127.0.0.1"),
            ("127.0.0.1", ["10.0.0.1"], "127.0.0.1"),
            ("127.0.0.1", None, "127.0.0.1"),
        ):
            with self.subTest(par=par, encaminhados=encaminhados):
                self.assertEqual(fronteira.endereco_do_cliente(par, encaminhados, proxies), esperado)

    def test_trusted_proxies_vem_do_ambiente_e_recusa_lixo(self):
        with unittest.mock.patch.dict(os.environ, {"TRUSTED_PROXIES": "172.18.0.0/16", "ALLOWED_HOSTS": "A.exemplo, b:9090"}):
            lido = config.Settings.from_env()
        self.assertEqual([str(rede) for rede in lido.trusted_proxies], ["172.18.0.0/16"])
        self.assertEqual(lido.allowed_hosts, ("a.exemplo", "b"))
        with unittest.mock.patch.dict(os.environ, {"TRUSTED_PROXIES": "meu-proxy"}):
            with self.assertRaisesRegex(ValueError, "TRUSTED_PROXIES"):
                config.Settings.from_env()


class TestNomesAtendidos(_Painel):
    def status(self, host: str, rota: str = "/login") -> int:
        return self.pede("GET", rota, cabecalhos={"Host": host})[0]

    def test_um_nome_desconhecido_recebe_421(self):
        for host in ("127.0.0.1:9", "[::1]:9090", "192.168.1.20:9091", "localhost:9090",
                     "painel-sync:9090", "painel.localhost"):
            with self.subTest(host=host):
                self.assertEqual(self.status(host), 200)
        for host in ("rebind.atacante.exemplo:9090", "atacante.exemplo", "[:"):
            with self.subTest(host=host):
                self.assertEqual(self.status(host), 421)
        # O probe de saúde não entrega nada, e quem o chama nem sempre escolhe o nome.
        self.assertNotEqual(self.status("atacante.exemplo", "/healthz"), 421)

    def test_o_nome_publico_do_sso_e_os_listados_sao_atendidos(self):
        self.assertEqual(self.status("painel.publico.exemplo"), 421)
        self.liga_sso()
        self.assertEqual(self.status("painel.publico.exemplo"), 200)
        self.liga(allowed_hosts=modulo("fronteira").le_nomes_permitidos("painel.empresa.exemplo"))
        self.assertEqual(self.status("Painel.Empresa.exemplo:8443"), 200)

    def test_nem_a_porta_basic_age_por_um_nome_desconhecido(self):
        cabecalhos = dict(basic("operador", SENHA), **{
            "Host": "rebind.atacante.exemplo",
            "Origin": "http://rebind.atacante.exemplo",
            "Content-Type": "application/x-www-form-urlencoded",
        })
        self.assertEqual(self.troca(cabecalhos)[0], 421)
        self.assertEqual(self.senha_em_vigor(), SENHA)


class TestConexoesEPrazo(_Painel):
    def test_alem_do_teto_a_conexao_recebe_503(self):
        class Pequeno(web.QuietThreadingHTTPServer):
            limite = 2

        servidor = Pequeno(("127.0.0.1", 0), web.DashboardHandler)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        self.addCleanup(servidor.server_close)
        self.addCleanup(servidor.shutdown)
        self.porta = servidor.server_port
        paradas = [socket.create_connection(("127.0.0.1", self.porta), timeout=5) for _ in range(2)]
        try:
            time.sleep(0.3)
            # A recusa chega sem pedido nenhum: é escrita assim que a conexão é aceita.
            with socket.create_connection(("127.0.0.1", self.porta), timeout=5) as excedente:
                self.assertIn(b" 503 ", excedente.recv(200))
        finally:
            for parada in paradas:
                parada.close()
        time.sleep(0.3)
        self.assertEqual(self.pede("GET", "/robots.txt")[0], 200)

    def gota_a_gota(self, comeco: bytes, segundos: float = 6.0) -> bool:
        """Manda um byte a cada 0,2 s. True se o servidor desistiu antes do tempo."""
        with socket.create_connection(("127.0.0.1", self.porta), timeout=5) as conexao:
            conexao.sendall(comeco)
            fim = time.monotonic() + segundos
            while time.monotonic() < fim:
                try:
                    conexao.sendall(b"a")
                    if select.select([conexao], [], [], 0.2)[0] and not conexao.recv(4096):
                        return True
                except OSError:
                    return True
        return False

    def test_o_pedido_inteiro_tem_prazo(self):
        with unittest.mock.patch.object(web.DashboardHandler, "PRAZO_DO_PEDIDO", 1.0, create=True):
            self.assertTrue(self.gota_a_gota(b"GET /robots.txt HTTP/1.1\r\nX-Gota: "))
            self.assertTrue(self.gota_a_gota(
                b"POST /login HTTP/1.1\r\nHost: localhost\r\nContent-Length: 4000\r\n\r\n"
            ))
            self.assertEqual(self.pede("GET", "/robots.txt")[0], 200)


class _PageScripts(HTMLParser):
    def __init__(self, page):
        super().__init__()
        self.scripts = []
        self.cdn_links = []
        self.handlers = []
        self.current = None
        self.feed(page)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.handlers.extend(name for name, _ in attrs if re.fullmatch(r"on[a-z]+", name))
        # The first occurrence of an HTML attribute wins.
        attributes = dict(reversed(attrs))
        if tag == "script":
            self.current = attributes
            self.body = []
        elif tag == "link" and urlsplit(attributes.get("href") or "").hostname == "cdn.jsdelivr.net":
            self.cdn_links.append(attributes)

    def handle_data(self, data):
        if self.current is not None:
            self.body.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.current is not None:
            self.scripts.append((self.current, "".join(self.body)))
            self.current = None


class TestPageScripts(unittest.TestCase):
    def test_cdn_links_use_the_exact_host(self):
        page = _PageScripts(
            '<link href="https://CDN.JSDELIVR.NET/asset.css">'
            '<link href="https://cdn.jsdelivr.net.example.org/extra.css">'
            '<link href="/other?file=cdn.jsdelivr.net">'
        )
        self.assertEqual(page.cdn_links, [{"href": "https://CDN.JSDELIVR.NET/asset.css"}])

    def test_mixed_case_tags_and_attributes_keep_the_exact_inline_text(self):
        page = _PageScripts(
            '<ScRiPt>if (a < b && c > d) f("&amp;");</SCRIPT>'
            "<SCRIPT SRC='/asset.js' onLoad = 'run()'></sCrIpT>"
            "<button ONCLICK='go()'>Run</button>"
        )
        self.assertEqual(page.scripts, [({}, 'if (a < b && c > d) f("&amp;");'),
                                        ({"src": "/asset.js", "onload": "run()"}, "")])
        self.assertEqual(page.handlers, ["onload", "onclick"])


class TestOQueAPaginaExecuta(_Painel):
    def paginas(self):
        cookie = self.sessao()
        yield self.pede("GET", "/login")
        yield self.pede("GET", "/", cabecalhos={"Cookie": cookie})
        yield self.pede("GET", "/credenciais-atualizadas")
        for _ in range(protecao.FALHAS_ATE_DESAFIO):
            self.entra("operador", "Senha-Errada-1!")
        yield self.pede("GET", "/login")

    def test_todo_script_esta_na_politica_e_o_cdn_tem_integridade(self):
        for status, cabecalhos, pagina in self.paginas():
            self.assertEqual(status, 200)
            diretiva = re.search(r"script-src ([^;]*)", cabecalhos["Content-Security-Policy"]).group(1)
            self.assertNotIn("unsafe-inline", diretiva)
            permitidos = diretiva.split()
            assets = _PageScripts(pagina)
            self.assertIsNone(assets.current, "Unclosed script")
            self.assertEqual(assets.handlers, [])
            external = list(assets.cdn_links)
            for attrs, code in assets.scripts:
                if "src" in attrs:
                    self.assertIn(attrs["src"], permitidos)
                    external.append(attrs)
                else:
                    fingerprint = base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
                    self.assertIn(f"'sha256-{fingerprint}'", permitidos, code[:80])
            for attrs in external:
                self.assertRegex(attrs.get("integrity") or "", r"^sha384-[A-Za-z0-9+/]{64}\Z")
                self.assertEqual(attrs.get("crossorigin"), "anonymous")


class TestLinhasNoLog(_Painel):
    def linhas(self, captura, trecho: str) -> list:
        return [linha for linha in captura.output if trecho in linha]

    def test_o_teto_atingido_deixa_uma_linha_so(self):
        with self.assertLogs(logs.get_logger(), level="WARNING") as captura:
            for _ in range(protecao.TENTATIVAS_POR_JANELA + 4):
                self.entra("operador", "Senha-Errada-1!")
            for _ in range(protecao.TENTATIVAS_POR_JANELA + 4):
                self.pede("GET", "/api/status", cabecalhos=basic("operador", "Senha-Errada-1!"))
        self.assertEqual(len(self.linhas(captura, "teto de tentativas atingido, de 127.0.0.1")), 1)
        self.assertEqual(len(self.linhas(captura, "teto de tentativas atingido na porta Basic")), 1)

    def test_o_desafio_recusado_deixa_linha(self):
        with self.assertLogs(logs.get_logger(), level="WARNING") as captura:
            for _ in range(protecao.FALHAS_ATE_DESAFIO + 1):
                self.entra("operador", "Senha-Errada-1!")
        self.assertEqual(len(self.linhas(captura, "desafio recusado")), 1)


class TestArquivosSoDoDono(unittest.TestCase):
    def modo(self, caminho: str) -> int:
        return stat.S_IMODE(os.stat(caminho).st_mode)

    def test_o_log_nasce_e_fica_0600(self):
        registrador = logging.getLogger(logs.APELIDO)
        antigos = list(registrador.handlers)
        anterior = os.umask(0o022)
        self.addCleanup(os.umask, anterior)
        for existe in (False, True):
            with self.subTest(existe=existe), tempfile.TemporaryDirectory() as pasta:
                caminho = os.path.join(pasta, logs.LOG_FILE_NAME)
                if existe:
                    with open(caminho, "w", encoding="utf-8"):
                        pass
                    os.chmod(caminho, 0o644)
                with unittest.mock.patch.object(logs, "_logger", None), \
                        unittest.mock.patch.dict(os.environ, {"LOG_DIR": pasta, "LOG_TO_STDOUT": "0"}):
                    logs.setup_logging()
                try:
                    self.assertEqual(self.modo(caminho), 0o600)
                finally:
                    for novo in list(registrador.handlers):
                        novo.close()
                    registrador.handlers[:] = antigos

    def test_o_banco_de_preferencias_nao_muda_o_alvo_de_um_link(self):
        with tempfile.TemporaryDirectory() as pasta:
            alvo, atalho = os.path.join(pasta, "alheio"), os.path.join(pasta, prefs.PREFS_FILE_NAME)
            with open(alvo, "w", encoding="utf-8"):
                pass
            os.chmod(alvo, 0o644)
            os.symlink(alvo, atalho)
            prefs.get_preference(atalho, "qualquer")
            self.assertEqual(self.modo(alvo), 0o644)


class TestDescobertaNaoVoltaParaDentro(unittest.TestCase):
    def test_um_provedor_de_fora_nao_manda_para_o_loopback(self):
        from litellm_rtksync.oidc_transport import redirect_target as segue

        for para in ("http://127.0.0.1:9/x", "http://localhost/x", "https://127.0.0.1/x"):
            with self.subTest(para=para):
                self.assertIsNone(segue("https://idp.exemplo/.well-known/openid-configuration", para))
        self.assertIsNotNone(segue("http://127.0.0.1:8/a", "http://127.0.0.1:9/b"))


class TestSsoHasItsOwnWindow(_Painel):
    def test_a_cross_site_embed_neither_starts_the_flow_nor_counts(self):
        self.liga_sso()
        for extra in ({"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Dest": "image"},
                      {"Sec-Fetch-Site": "same-site", "Sec-Fetch-Dest": "iframe"}):
            status = self.pede("GET", "/sso/oidc/iniciar", cabecalhos=extra)[0]
            self.assertEqual(status, 403, extra)
        self.assertEqual(protecao._tentativas, {})

    def test_a_flood_of_sso_returns_does_not_close_the_password_form(self):
        self.liga_sso()
        embedded = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Dest": "image"}
        for _ in range(protecao.TENTATIVAS_POR_JANELA * 2):
            self.pede("GET", "/sso/oidc/callback?code=x&state=y", cabecalhos=embedded)
        self.assertEqual(self.entra("operador", SENHA)[0], 302)


    def test_another_site_cannot_spend_the_sso_ceiling_through_the_return_routes(self):
        self.liga_sso()
        for method, route, dest in (("GET", "/sso/oidc/callback?code=x&state=y", "image"),
                                    ("POST", "/sso/saml/acs", "iframe")):
            embedded = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Dest": dest}
            status = self.pede(method, route, cabecalhos=embedded)[0]
            self.assertEqual(status, 403, route)
        self.assertEqual(protecao._tentativas, {})
        # The provider brings the browser back as a top-level document.
        returned = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Dest": "document"}
        self.assertNotEqual(self.pede("GET", "/sso/oidc/callback?code=x&state=y", cabecalhos=returned)[0], 403)


class TestSignOutOnlyFromThePanel(_Painel):
    def test_over_plain_http_a_get_needs_a_referer_of_this_panel(self):
        # No Origin and no Sec-Fetch: what a browser sends to a LAN address.
        cookie = self.sessao()
        for extra in ({"Referer": "http://127.0.0.1:3000/page"}, {}):
            status = self.pede("GET", "/logout", cabecalhos=dict({"Cookie": cookie}, **extra))[0]
            self.assertEqual(status, 403, extra)
        self.assertEqual(self.pede("GET", "/api/status", cabecalhos={"Cookie": cookie})[0], 200)
        own = {"Cookie": cookie, "Referer": f"http://127.0.0.1:{self.porta}/"}
        self.assertEqual(self.pede("GET", "/logout", cabecalhos=own)[0], 302)
        self.assertEqual(self.pede("GET", "/api/status", cabecalhos={"Cookie": cookie})[0], 401)
    def test_another_port_of_the_same_site_cannot_end_the_session(self):
        cookie = self.sessao()
        outsiders = (("GET", {"Sec-Fetch-Site": "same-site"}),
                     ("POST", {"Sec-Fetch-Site": "same-site", "Origin": "http://127.0.0.1:3000"}))
        for metodo, extra in outsiders:
            status = self.pede(metodo, "/logout", "", dict({"Cookie": cookie}, **extra))[0]
            self.assertEqual(status, 403, metodo)
        self.assertEqual(self.pede("GET", "/api/status", cabecalhos={"Cookie": cookie})[0], 200)

    def test_a_typed_address_still_signs_out(self):
        cookie = self.sessao()
        self.assertEqual(self.pede("GET", "/logout", cabecalhos={"Cookie": cookie, "Sec-Fetch-Site": "none"})[0], 302)
        self.assertEqual(self.pede("GET", "/api/status", cabecalhos={"Cookie": cookie})[0], 401)


if __name__ == "__main__":
    unittest.main()
