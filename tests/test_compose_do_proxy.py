"""O que os composes entregam ao proxy, e como o healthcheck e o árbitro da bancada respondem."""

import os
import re
import shlex
import socket
import subprocess
import sys
import textwrap
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHAVES_DE_PROVEDOR = ("ANTHROPIC", "GEMINI", "GROQ", "MISTRAL", "OPENROUTER")
SEM_PROXY = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}


def compose(nome):
    with open(os.path.join(RAIZ, nome), encoding="utf-8") as arquivo:
        return arquivo.read()


def servico(texto, nome):
    """O bloco de um serviço: do nome dele até o próximo serviço."""
    bloco = texto[texto.index(f"\n  {nome}:\n") + 1:]
    fim = re.search(r"\n  [a-z0-9-]+:\n|\n[a-z]+:\n", bloco)
    return bloco[: fim.start()] if fim else bloco


class OQueOProxyRecebe(unittest.TestCase):
    def test_no_provider_key_goes_to_the_proxy_by_default(self):
        for nome in ("docker-compose.example.yml", "docker-compose.test.yml"):
            for provedor in CHAVES_DE_PROVEDOR:
                self.assertNotRegex(servico(compose(nome), "litellmrtk-router"),
                                    rf"(?m)^\s*- {provedor}_API_KEY=", nome)

    def test_the_proxy_ui_has_a_password_of_its_own(self):
        for nome in ("docker-compose.example.yml", "docker-compose.test.yml"):
            senha = re.findall(r"(?m)^\s*- UI_PASSWORD=(.*)$", servico(compose(nome), "litellmrtk-router"))
            self.assertEqual(len(senha), 1, nome)
            self.assertRegex(senha[0], r"^\$\{LITELLM_UI_PASSWORD:\?", nome)


class HealthcheckDoProxy(unittest.TestCase):
    def test_a_proxy_variable_does_not_reach_the_healthcheck(self):
        class Vivo(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_):
                pass

        servidor = ThreadingHTTPServer(("127.0.0.1", 4000), Vivo)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        self.addCleanup(servidor.server_close)
        self.addCleanup(servidor.shutdown)
        ambiente = {**SEM_PROXY, "HTTP_PROXY": "http://127.0.0.1:9", "http_proxy": "http://127.0.0.1:9"}
        for nome in ("docker-compose.example.yml", "docker-compose.test.yml"):
            comando = re.search(r"- CMD-SHELL\n\s*- >-\n\s*(.+)\n", servico(compose(nome), "litellmrtk-router"))
            comando = comando.group(1).replace("python -c", f"{shlex.quote(sys.executable)} -c", 1)
            saiu = subprocess.run(["sh", "-c", comando], env=ambiente, capture_output=True, timeout=30)
            self.assertEqual(saiu.returncode, 0, f"{nome}: {saiu.stderr.decode()[-300:]}")


class ArbitroDaBancada(unittest.TestCase):
    def test_it_answers_the_post_a_gateway_sends(self):
        bloco = servico(compose("docker-compose.egress-test.yml"), "echo")
        codigo = textwrap.dedent(re.search(r"- \|\n((?: {8}.*\n|\n)+)", bloco).group(1))
        with socket.socket() as livre:
            livre.bind(("127.0.0.1", 0))
            porta = livre.getsockname()[1]
        processo = subprocess.Popen([sys.executable, "-c", codigo.replace("8080", str(porta))],
                                    stdout=subprocess.DEVNULL, env=SEM_PROXY)
        self.addCleanup(processo.wait)
        self.addCleanup(processo.kill)
        abre = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        pedido = urllib.request.Request(f"http://127.0.0.1:{porta}/v1/chat/completions", data=b"{}")
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", porta), timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        with abre(pedido, timeout=5) as resposta:
            self.assertIn('"seen_from": "127.0.0.1"', resposta.read().decode())


if __name__ == "__main__":
    unittest.main()
