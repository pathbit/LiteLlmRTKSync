"""Uma resposta não passa de um teto, e um ciclo não passa de um prazo."""

import io
import json
import threading
import time
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from litellm_rtksync import gateway
from litellm_rtksync.config import Settings
from litellm_rtksync.gateway import GatewayClient, GatewayError, SyncEngine


class Resposta(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def servidor(caso, responde):
    class Tratador(BaseHTTPRequestHandler):
        def do_GET(self):
            responde(self)

        def log_message(self, *_):
            pass

    s = ThreadingHTTPServer(("127.0.0.1", 0), Tratador)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    caso.addCleanup(s.server_close)
    caso.addCleanup(s.shutdown)
    return f"http://127.0.0.1:{s.server_address[1]}"


def ciclo_com_prazo_de_um_segundo(cliente):
    motor = SyncEngine(Settings(sync_interval=1, validate_credentials=False), client=cliente)
    with patch.object(gateway, "PRAZO_MINIMO_DO_CICLO", 1.0, create=True):
        inicio = time.monotonic()
        resumo = motor.sync_all()
    return resumo, time.monotonic() - inicio


class PrazoDoCiclo(unittest.TestCase):
    def test_a_pagination_without_end_stops_at_the_deadline(self):
        def abre(pedido, timeout=None):
            consulta = urllib.parse.parse_qs(urllib.parse.urlsplit(pedido.full_url).query)
            if "page" not in consulta:
                return Resposta(b"[]" if "/team/" in pedido.full_url else b'{"data": []}')
            time.sleep(0.05)
            chave = {"token": consulta["page"][0], "key_alias": consulta["page"][0]}
            return Resposta(json.dumps({"keys": [chave], "total_pages": 10**6}).encode())

        with patch.object(gateway, "LIMITE_DE_PAGINAS", 100):
            resumo, durou = ciclo_com_prazo_de_um_segundo(GatewayClient("http://proxy:4000", "mk", opener=abre))
        self.assertLess(durou, 3)
        self.assertFalse(resumo["success"])
        self.assertTrue([e for e in resumo["errors"] if "prazo" in e], resumo["errors"])

    def test_a_trickled_body_stops_at_the_deadline(self):
        def goteja(tratador):
            tratador.send_response(200)
            tratador.send_header("Content-Length", "30")
            tratador.end_headers()
            try:
                for _ in range(30):
                    tratador.wfile.write(b" ")
                    tratador.wfile.flush()
                    time.sleep(0.2)
            except OSError:
                pass

        resumo, durou = ciclo_com_prazo_de_um_segundo(GatewayClient(servidor(self, goteja), "mk"))
        self.assertLess(durou, 3)
        self.assertTrue([e for e in resumo["errors"] if "prazo" in e], resumo["errors"])

    def test_the_deadline_of_the_cycle_does_not_reach_another_thread(self):
        api = GatewayClient("http://proxy:4000", "mk", opener=lambda pedido, timeout=None: Resposta(b"{}"))
        visto = []
        with gateway.prazo_de_leitura(0):
            outra = threading.Thread(target=lambda: visto.append(api.health()))
            outra.start()
            outra.join()
        self.assertEqual(visto, [True])


class TetoDaResposta(unittest.TestCase):
    def test_a_body_over_the_cap_is_a_failed_read(self):
        corpo = json.dumps({"keys": [], "total_pages": 1, "enchimento": "A" * (2 * 1024 * 1024)}).encode()
        api = GatewayClient("http://proxy:4000", "mk", opener=lambda pedido, timeout=None: Resposta(corpo))
        with patch.object(gateway, "LIMITE_DO_CORPO", 1024 * 1024, create=True):
            with self.assertRaisesRegex(GatewayError, "MiB"):
                api.list_keys()
        self.assertFalse(api.health())

    def test_a_body_cut_short_is_still_a_failed_read(self):
        def corta(tratador):
            tratador.send_response(200)
            tratador.send_header("Content-Length", "100")
            tratador.end_headers()
            tratador.wfile.write(b'{"teams": []')
            tratador.close_connection = True

        api = GatewayClient(servidor(self, corta), "mk")
        with self.assertRaisesRegex(GatewayError, "IncompleteRead"):
            api.list_teams()


if __name__ == "__main__":
    unittest.main()
