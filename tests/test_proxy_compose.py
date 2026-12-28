"""What the composes hand to the proxy, and how the healthcheck and the test bench referee answer."""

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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROVIDER_KEYS = ("ANTHROPIC", "GEMINI", "GROQ", "MISTRAL", "OPENROUTER")
NO_PROXY_ENV = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}


def compose(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as file_path:
        return file_path.read()


def service(text, name):
    """A service's block: from its name to the next service."""
    block = text[text.index(f"\n  {name}:\n") + 1:]
    end = re.search(r"\n  [a-z0-9-]+:\n|\n[a-z]+:\n", block)
    return block[: end.start()] if end else block


class WhatTheProxyReceives(unittest.TestCase):
    def test_no_provider_key_goes_to_the_proxy_by_default(self):
        for name in ("docker-compose.example.yml", "docker-compose.test.yml"):
            for provider in PROVIDER_KEYS:
                self.assertNotRegex(service(compose(name), "litellmrtk-router"),
                                    rf"(?m)^\s*- {provider}_API_KEY=", name)

    def test_the_proxy_ui_has_a_password_of_its_own(self):
        for name in ("docker-compose.example.yml", "docker-compose.test.yml"):
            password = re.findall(r"(?m)^\s*- UI_PASSWORD=(.*)$", service(compose(name), "litellmrtk-router"))
            self.assertEqual(len(password), 1, name)
            self.assertRegex(password[0], r"^\$\{LITELLM_UI_PASSWORD:\?", name)


class ProxyHealthcheck(unittest.TestCase):
    def test_a_proxy_variable_does_not_reach_the_healthcheck(self):
        requests = []

        class Alive(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Alive)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        env = {**NO_PROXY_ENV, "HTTP_PROXY": "http://127.0.0.1:9", "http_proxy": "http://127.0.0.1:9"}
        for name in ("docker-compose.example.yml", "docker-compose.test.yml"):
            command = re.search(r"- CMD-SHELL\n\s*- >-\n\s*(.+)\n", service(compose(name), "litellmrtk-router"))
            # Keep checking the production address before routing this probe to our local fixture.
            target = "http://127.0.0.1:4000/health/liveliness"
            self.assertEqual(command.group(1).count(target), 1, name)
            command = command.group(1).replace(target, f"http://127.0.0.1:{server.server_port}/health/liveliness")
            command = command.replace("python -c", f"{shlex.quote(sys.executable)} -c", 1)
            requests.clear()
            was_sent = subprocess.run(["sh", "-c", command], env=env, capture_output=True, timeout=30)
            self.assertEqual(was_sent.returncode, 0, f"{name}: {was_sent.stderr.decode()[-300:]}")
            self.assertEqual(requests, ["/health/liveliness"], name)


class BenchArbiter(unittest.TestCase):
    def test_it_answers_the_post_a_gateway_sends(self):
        block = service(compose("docker-compose.egress-test.yml"), "echo")
        code = textwrap.dedent(re.search(r"- \|\n((?: {8}.*\n|\n)+)", block).group(1))
        with socket.socket() as free_socket:
            free_socket.bind(("127.0.0.1", 0))
            port = free_socket.getsockname()[1]
        process = subprocess.Popen([sys.executable, "-c", code.replace("8080", str(port))],
                                    stdout=subprocess.DEVNULL, env=NO_PROXY_ENV)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        open_url = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        request = urllib.request.Request(f"http://127.0.0.1:{port}/v1/chat/completions", data=b"{}")
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        with open_url(request, timeout=5) as response:
            self.assertIn('"seen_from": "127.0.0.1"', response.read().decode())


if __name__ == "__main__":
    unittest.main()
