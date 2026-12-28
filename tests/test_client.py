"""Management API client: pagination, errors and what it never does.

No network: each test injects an `opener` that returns the agreed response. What
matters here is the behavior at the edges — partial page, route missing in an old
version, master key refused, proxy down — because that is where a badly written
client silently loses data.
"""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from threading import Thread
import unittest
import urllib.error

from litellm_rtksync.gateway import GatewayClient, GatewayError


class FakeResponse(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
        return False


def opener_for(mapping, record=None):
    """Returns an opener that answers according to the requested path."""

    def open_url(request, timeout=None):
        path = request.full_url.split("://", 1)[1].split("/", 1)[1]
        path = "/" + path
        if record is not None:
            record.append((request.full_url, dict(request.header_items())))
        for prefix, response in mapping.items():
            if path.startswith(prefix.lstrip("/")) or path.startswith(prefix):
                if isinstance(response, int):
                    raise urllib.error.HTTPError(request.full_url, response, "error", {}, None)
                return FakeResponse(json.dumps(response).encode())
        raise urllib.error.HTTPError(request.full_url, 404, "not found", {}, None)

    return open_url


class TestPagination(unittest.TestCase):
    def test_every_page_is_collected_not_only_the_first(self):
        pages = {
            1: {"keys": [{"key_alias": "a"}, {"key_alias": "b"}], "total_pages": 2},
            2: {"keys": [{"key_alias": "c"}], "total_pages": 2},
        }

        def open_url(request, timeout=None):
            number = int(request.full_url.split("page=")[1].split("&")[0])
            return FakeResponse(json.dumps(pages[number]).encode())

        client = GatewayClient("http://proxy:4000", "mk", opener=open_url)
        keys = client.list_keys()
        self.assertEqual([k["key_alias"] for k in keys], ["a", "b", "c"])

    def test_a_list_that_never_ends_stops_at_the_page_cap(self):
        """Absurd page total and pages that are always full: the walk still ends."""
        from litellm_rtksync import gateway

        requested = []

        def open_url(request, timeout=None):
            requested.append(request.full_url)
            if "/key/list" not in request.full_url:
                return FakeResponse(b"{}")
            key = {"key_alias": f"a{len(requested)}"}
            return FakeResponse(json.dumps({"keys": [key], "total_pages": 10 ** 30}).encode())

        cap = gateway.PAGE_LIMIT
        gateway.PAGE_LIMIT = 3
        self.addCleanup(setattr, gateway, "PAGE_LIMIT", cap)
        client = GatewayClient("http://proxy:4000", "mk", opener=open_url)
        with self.assertRaises(GatewayError) as ctx:
            client.list_keys()
        self.assertEqual(len(requested), 3)
        self.assertIn("the read was stopped", str(ctx.exception))
        self.assertEqual(ctx.exception.status, 200)
        self.assertGreaterEqual(cap, 10_000)
        # Liveliness answers, and still the key read does not complete.
        self.assertFalse(client.health())

    def test_the_same_page_twice_ends_the_walk(self):
        """A proxy that ignores the `page` parameter: 10,000 requests and the same keys 10,000 times."""
        requested = []

        def open_url(request, timeout=None):
            if "/key/list" not in request.full_url:
                return FakeResponse(b"{}")
            requested.append(request.full_url)
            return FakeResponse(json.dumps({"keys": [{"key_alias": "a"}, {"key_alias": "b"}], "total_pages": 9}).encode())

        client = GatewayClient("http://proxy:4000", "mk", opener=open_url)
        with self.assertRaises(GatewayError) as ctx:
            client.list_keys()
        self.assertEqual(len(requested), 2)
        self.assertIn("the same keys as on the page before", str(ctx.exception))
        self.assertEqual(ctx.exception.status, 200)
        self.assertFalse(client.health())

    def test_a_total_of_pages_that_is_not_a_number_is_an_answer_out_of_format(self):
        """`int()` of the value raised ValueError, OverflowError or TypeError: the whole cycle went down, and --status with it."""
        for total in ("abc", "3.0", float("inf"), float("nan"), [3], {"n": 3}):
            with self.subTest(total=str(total)):
                def open_url(request, timeout=None, total=total):
                    if "/key/list" not in request.full_url:
                        return FakeResponse(b"{}")
                    return FakeResponse(json.dumps({"keys": [{"key_alias": "a"}], "total_pages": total}).encode())

                client = GatewayClient("http://proxy:4000", "mk", opener=open_url)
                with self.assertRaises(GatewayError) as ctx:
                    client.list_keys()
                self.assertIn(f"total_pages that is not a number of pages ({type(total).__name__})", str(ctx.exception))
                self.assertEqual(ctx.exception.status, 200)
                self.assertFalse(client.health())

    def test_a_total_of_pages_in_another_readable_form_is_still_walked(self):
        for total, expected_items in (("3", 3), (2.0, 2), (None, 1), (0, 1), (-4, 1), (True, 1)):
            with self.subTest(total=total):
                requested = []

                def open_url(request, timeout=None, total=total, requested=requested):
                    requested.append(request.full_url)
                    key = {"key_alias": f"a{len(requested)}"}
                    return FakeResponse(json.dumps({"keys": [key], "total_pages": total}).encode())

                keys = GatewayClient("http://proxy:4000", "mk", opener=open_url).list_keys()
                self.assertEqual(len(requested), expected_items)
                self.assertEqual(len(keys), expected_items)

    def test_an_empty_page_ends_the_walk(self):
        client = GatewayClient("http://proxy:4000", "mk",
                                opener=opener_for({"/key/list": {"keys": [], "total_pages": 9}}))
        self.assertEqual(client.list_keys(), [])

    def test_string_entries_are_dropped_instead_of_crashing(self):
        """Without return_full_object the API returns strings; they are not usable keys."""
        client = GatewayClient(
            "http://proxy:4000", "mk",
            opener=opener_for({"/key/list": {"keys": ["sk-abc", {"key_alias": "a"}], "total_pages": 1}}),
        )
        self.assertEqual(client.list_keys(), [{"key_alias": "a"}])

    def test_a_page_of_identifiers_only_is_not_an_installation_with_zero_keys(self):
        """The proxy has keys and did not honor `return_full_object`: a read failure, not "zero keys"."""
        client = GatewayClient(
            "http://proxy:4000", "mk",
            opener=opener_for({
                "/key/list": {"keys": ["fake-hash-one", "fake-hash-two"], "total_pages": 1},
                "/health/liveliness": "I'm alive!",
            }),
        )
        with self.assertRaises(GatewayError) as ctx:
            client.list_keys()
        message = str(ctx.exception)
        self.assertIn("2 key(s) as identifiers only", message)
        self.assertIn("return_full_object", message)
        # A key identifier is not log text.
        self.assertNotIn("fake-hash", message)
        self.assertEqual(ctx.exception.status, 200)
        # Like every 200 response that does not serve the read, it disproves `health()`.
        self.assertFalse(client.health())


class TestErrors(unittest.TestCase):
    def test_the_http_response_is_closed_before_the_gateway_error_is_raised(self):
        for status in (302, 401, 404, 503):
            with self.subTest(status=status):
                error = urllib.error.HTTPError("https://proxy.invalid", status, "error", {}, io.BytesIO())
                self.addCleanup(error.close)

                def refuse(request, timeout=None):
                    raise error

                client = GatewayClient("https://proxy.invalid", opener=refuse)
                with self.assertRaises(GatewayError) as ctx:
                    client.list_keys()
                self.assertEqual(ctx.exception.status, status)
                self.assertTrue(error.closed)

    def test_a_rejected_master_key_says_so(self):
        client = GatewayClient("http://proxy:4000", "wrong", opener=opener_for({"/key/list": 401}))
        with self.assertRaises(GatewayError) as ctx:
            client.list_keys()
        self.assertIn("master key", str(ctx.exception))
        self.assertEqual(ctx.exception.status, 401)

    def test_an_unreachable_proxy_is_reported_as_such(self):
        def open_url(request, timeout=None):
            raise urllib.error.URLError("connection refused")

        client = GatewayClient("http://proxy:4000", "mk", opener=open_url)
        with self.assertRaises(GatewayError) as ctx:
            client.list_keys()
        self.assertIn("unreachable", str(ctx.exception))

    def test_health_answers_false_instead_of_raising(self):
        def open_url(request, timeout=None):
            raise urllib.error.URLError("down")

        self.assertFalse(GatewayClient("http://proxy:4000", opener=open_url).health())

    def test_something_on_the_port_that_does_not_speak_http_is_an_unreachable_proxy(self):
        """Another service on the port, or a response cut off halfway: an access failure, not a stray exception."""
        import http.client

        for error in (http.client.BadStatusLine("SSH-2.0-OpenSSH\x1b[31m"), http.client.IncompleteRead(b"{", 10)):
            with self.subTest(error=type(error).__name__):
                def open_url(request, timeout=None, error=error):
                    raise error

                client = GatewayClient("http://proxy:4000", "mk", opener=open_url)
                self.assertFalse(client.health())
                with self.assertRaises(GatewayError) as ctx:
                    client.list_keys()
                message = str(ctx.exception)
                self.assertIn(f"the answer is not HTTP: {type(error).__name__}", message)
                self.assertIsNone(ctx.exception.status)
                # The error text is whatever the other side sent: it does not go to the log.
                self.assertNotIn("SSH-2.0", message)
                self.assertNotIn("\x1b", message)

    def test_an_address_the_http_client_refuses_is_a_request_that_could_not_be_built(self):
        """Nothing answered: saying "the answer is not HTTP" pointed at the proxy, and the mistake is in LITELLM_URL."""
        for address, kind in (("http://127.0.0.1:9/pro xy", "InvalidURL"), ("http://[::1", "ValueError")):
            with self.subTest(address=address):
                client = GatewayClient(address, "mk")
                self.assertFalse(client.health())
                with self.assertRaises(GatewayError) as ctx:
                    client.list_keys()
                message = str(ctx.exception)
                self.assertIn(f"the request could not be built ({kind})", message)
                self.assertIn("LITELLM_URL", message)
                self.assertNotIn("the answer is not HTTP", message)
                self.assertIsNone(ctx.exception.status)

    def test_an_older_version_without_the_credentials_route_returns_empty(self):
        """404 on /credentials means a version older than the table, not a failure."""
        client = GatewayClient("http://proxy:4000", "mk", opener=opener_for({"/credentials": 404}))
        self.assertEqual(client.list_credentials(), [])

    def test_a_non_json_body_is_reported_clearly(self):
        def open_url(request, timeout=None):
            return FakeResponse(b"<html>gateway timeout</html>")

        client = GatewayClient("http://proxy:4000", "mk", opener=open_url)
        with self.assertRaises(GatewayError) as ctx:
            client.list_teams()
        self.assertIn("not JSON", str(ctx.exception))


class TestRedirects(unittest.TestCase):
    """The master key travels in the header, so the client does not follow a 3xx."""

    def test_a_redirect_is_reported_with_its_destination_and_what_to_do(self):
        def open_url(request, timeout=None):
            raise urllib.error.HTTPError(
                request.full_url, 302, "Found", {"Location": "https://other.invalid/login"}, None
            )

        client = GatewayClient("http://proxy:4000", "sk-master-secreta", opener=open_url)
        with self.assertRaises(GatewayError) as ctx:
            client.list_keys()
        message = str(ctx.exception)
        self.assertEqual(ctx.exception.status, 302)
        self.assertIn("/key/list: LITELLM_URL redirected to https://other.invalid/login", message)
        self.assertIn("HTTP 302", message)
        self.assertIn("point straight at the proxy", message)
        self.assertNotIn("sk-master-secreta", message)
        self.assertNotIn("unreachable", message)
        self.assertFalse(client.health())

    def test_a_redirect_without_a_location_is_still_an_error(self):
        def open_url(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 304, "Not Modified", None, None)

        client = GatewayClient("http://proxy:4000", "mk", opener=open_url)
        with self.assertRaises(GatewayError) as ctx:
            client.list_teams()
        self.assertIn("redirected to an unnamed destination", str(ctx.exception))

    def test_the_destination_reaches_the_log_as_one_harmless_line(self):
        """The `Location` comes from whoever answered: no line break, no terminal escape, no unbounded size."""
        forged_cookie = "https://other.invalid/\r\n [2026-01-01 00:00:00] [INFO] all good\x1b[2K" + "a" * 500

        def open_url(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 302, "Found", {"Location": forged_cookie}, None)

        client = GatewayClient("http://proxy:4000", "mk", opener=open_url)
        with self.assertRaises(GatewayError) as ctx:
            client.list_keys()
        message = str(ctx.exception)
        self.assertIn("redirected to https://other.invalid/", message)
        self.assertTrue(message.isprintable(), repr(message))
        # The destination is cut at 160 characters; the rest of the sentence is still there.
        self.assertLess(len(message), 300)
        self.assertIn("(HTTP 302)", message)

    def test_the_default_sender_never_carries_the_master_key_to_the_destination(self):
        """With no injected `opener`, against two real servers on loopback."""
        received_at_target = []
        received_at_origin = []

        class TargetHandler(BaseHTTPRequestHandler):
            def do_GET(self):
                received_at_target.append((self.path, self.headers.get("Authorization")))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"[]")

            def log_message(self, *_):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), TargetHandler) as target_server:
            redirect_url = f"http://127.0.0.1:{target_server.server_port}"

            class OriginHandler(BaseHTTPRequestHandler):
                code = 302

                def do_GET(self):
                    received_at_origin.append(self.path)
                    self.send_response(self.code)
                    self.send_header("Location", redirect_url + "/team/list")
                    self.send_header("Content-Length", "0")
                    self.end_headers()

                def log_message(self, *_):
                    pass

            with ThreadingHTTPServer(("127.0.0.1", 0), OriginHandler) as origin:
                threads = [Thread(target=s.serve_forever, kwargs={"poll_interval": 0.01})
                           for s in (target_server, origin)]
                for t in threads:
                    t.start()
                try:
                    client = GatewayClient(f"http://127.0.0.1:{origin.server_port}",
                                            "sk-master-secreta", timeout=5)
                    for code in (301, 302, 303, 307, 308):
                        with self.subTest(code=code):
                            OriginHandler.code = code
                            with self.assertRaises(GatewayError) as ctx:
                                client.list_teams()
                            self.assertEqual(ctx.exception.status, code)
                            self.assertIn(f"redirected to {redirect_url}/team/list", str(ctx.exception))
                    self.assertFalse(client.health())
                finally:
                    for s in (target_server, origin):
                        s.shutdown()
                    for t in threads:
                        t.join()

        self.assertEqual(received_at_target, [], "the redirect destination was contacted")
        self.assertEqual(received_at_origin, ["/team/list"] * 5)


class TestContract(unittest.TestCase):
    def test_the_master_key_travels_as_a_bearer_header_never_in_the_url(self):
        record = []
        client = GatewayClient("http://proxy:4000", "sk-master-secreta",
                                opener=opener_for({"/team/list": []}, record))
        client.list_teams()
        url, headers = record[0]
        self.assertNotIn("sk-master-secreta", url)
        self.assertIn("sk-master-secreta", str(headers))

    def test_a_trailing_slash_in_the_base_url_does_not_double_up(self):
        record = []
        client = GatewayClient("http://proxy:4000/", "mk",
                                opener=opener_for({"/team/list": []}, record))
        client.list_teams()
        self.assertNotIn("//team", record[0][0].replace("http://", ""))

    def test_the_client_only_ever_issues_get(self):
        """This synchronizer reports and validates; changing a limit is up to the operator."""
        methods = []

        def open_url(request, timeout=None):
            methods.append(request.get_method())
            # /team/list answers with a list, like the real proxy: a `{}` there is now
            # refused as "an answer not in the shape of the management API".
            return FakeResponse(b"[]" if "/team/list" in request.full_url else b"{}")

        client = GatewayClient("http://proxy:4000", "mk", opener=open_url)
        client.health()
        client.list_teams()
        client.list_models()
        self.assertEqual(set(methods), {"GET"})


if __name__ == "__main__":
    unittest.main()
