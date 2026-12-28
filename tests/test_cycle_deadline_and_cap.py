"""A response does not go past a cap, and a cycle does not go past a deadline."""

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


class FakeHttpResponse(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def server(test_case, respond):
    class FakeProxyHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            respond(self)

        def log_message(self, *_):
            pass

    s = ThreadingHTTPServer(("127.0.0.1", 0), FakeProxyHandler)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    test_case.addCleanup(s.server_close)
    test_case.addCleanup(s.shutdown)
    return f"http://127.0.0.1:{s.server_address[1]}"


def cycle_with_one_second_deadline(client):
    engine = SyncEngine(Settings(sync_interval=1, validate_credentials=False), client=client)
    with patch.object(gateway, "MIN_CYCLE_DEADLINE", 1.0, create=True):
        start = time.monotonic()
        digest = engine.sync_all()
    return digest, time.monotonic() - start


class CycleDeadline(unittest.TestCase):
    def test_a_pagination_without_end_stops_at_the_deadline(self):
        def open_request(request, timeout=None):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(request.full_url).query)
            if "page" not in query:
                return FakeHttpResponse(b"[]" if "/team/" in request.full_url else b'{"data": []}')
            time.sleep(0.05)
            key = {"token": query["page"][0], "key_alias": query["page"][0]}
            return FakeHttpResponse(json.dumps({"keys": [key], "total_pages": 10**6}).encode())

        with patch.object(gateway, "PAGE_LIMIT", 100):
            digest, elapsed = cycle_with_one_second_deadline(GatewayClient("http://proxy:4000", "mk", opener=open_request))
        self.assertLess(elapsed, 3)
        self.assertFalse(digest["success"])
        self.assertTrue([e for e in digest["errors"] if "ran out of time" in e], digest["errors"])

    def test_a_trickled_body_stops_at_the_deadline(self):
        def drip(handler):
            handler.send_response(200)
            handler.send_header("Content-Length", "30")
            handler.end_headers()
            try:
                for _ in range(30):
                    handler.wfile.write(b" ")
                    handler.wfile.flush()
                    time.sleep(0.2)
            except OSError:
                pass

        digest, elapsed = cycle_with_one_second_deadline(GatewayClient(server(self, drip), "mk"))
        self.assertLess(elapsed, 3)
        self.assertTrue([e for e in digest["errors"] if "ran out of time" in e], digest["errors"])

    def test_the_deadline_of_the_cycle_does_not_reach_another_thread(self):
        api = GatewayClient("http://proxy:4000", "mk", opener=lambda request, timeout=None: FakeHttpResponse(b"{}"))
        seen = []
        with gateway.read_deadline(0):
            another = threading.Thread(target=lambda: seen.append(api.health()))
            another.start()
            another.join()
        self.assertEqual(seen, [True])


class ResponseCap(unittest.TestCase):
    def test_a_body_over_the_cap_is_a_failed_read(self):
        body = json.dumps({"keys": [], "total_pages": 1, "padding": "A" * (2 * 1024 * 1024)}).encode()
        api = GatewayClient("http://proxy:4000", "mk", opener=lambda request, timeout=None: FakeHttpResponse(body))
        with patch.object(gateway, "BODY_LIMIT", 1024 * 1024, create=True):
            with self.assertRaisesRegex(GatewayError, "MiB"):
                api.list_keys()
        self.assertFalse(api.health())

    def test_a_body_cut_short_is_still_a_failed_read(self):
        def cut_short(handler):
            handler.send_response(200)
            handler.send_header("Content-Length", "100")
            handler.end_headers()
            handler.wfile.write(b'{"teams": []')
            handler.close_connection = True

        api = GatewayClient(server(self, cut_short), "mk")
        with self.assertRaisesRegex(GatewayError, "IncompleteRead"):
            api.list_teams()


if __name__ == "__main__":
    unittest.main()
