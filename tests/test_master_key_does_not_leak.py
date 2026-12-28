"""The master key does not appear in an error message, log or cycle history.

A secret mounted from a file usually arrives with a "\\n" at the end.
`http.client` refuses the header and writes the whole value into the exception
(`Invalid header value b'Bearer <the key>\\n'`). That exception was an
"unexpected" error of the cycle: the message went to the `[FAILURE] Cycle
interrupted` line of the log and to the history the dashboard shows — with the
master key inside.

Two barriers, each with the test that pins it:

- startup refuses a `LITELLM_MASTER_KEY` with a line break, naming the variable
  and never the value;
- the client, if it still receives a key that does not fit in a header, returns a
  `GatewayError` that states the type of the error and nothing of the value.
"""

from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from tempfile import TemporaryDirectory
from threading import Thread
import traceback
import unittest
from unittest.mock import patch

from litellm_rtksync.cli import main
from litellm_rtksync.config import Settings
from litellm_rtksync.gateway import GatewayClient, GatewayError, SyncEngine
from litellm_rtksync.logs import get_logger

SECRET = "sk-FAKE-0123456789abcdef"


class FakeProxy(BaseHTTPRequestHandler):
    """Answers like a healthy, empty proxy; records what it received."""

    received = []

    def do_GET(self):
        type(self).received.append(self.path)
        body = b'{"keys":[],"total_pages":1}' if self.path.startswith("/key/list") else b"[]"
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class TestClientWithKeyThatDoesNotFitAHeader(unittest.TestCase):
    """No `opener` injected: it is the real `http.client` that refuses the header."""

    def setUp(self):
        FakeProxy.received = []
        self.proxy = ThreadingHTTPServer(("127.0.0.1", 0), FakeProxy)
        self.thread = Thread(target=self.proxy.serve_forever, kwargs={"poll_interval": 0.01})
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.proxy.server_port}"

    def tearDown(self):
        self.proxy.shutdown()
        self.thread.join()
        self.proxy.server_close()

    def test_the_error_names_the_variable_and_never_the_value(self):
        for key in (SECRET + "\n", SECRET + "\r\n", "sk-\n" + SECRET, SECRET + "\u2014"):
            with self.subTest(key=repr(key)):
                client = GatewayClient(self.url, key, timeout=5)
                with self.assertRaises(GatewayError) as ctx:
                    client.list_keys()
                message = str(ctx.exception)
                self.assertIn("LITELLM_MASTER_KEY", message)
                self.assertNotIn(SECRET, message)
                # Not through the original exception either: whoever logs the traceback does not see it.
                trace = "".join(traceback.format_exception(ctx.exception))
                self.assertNotIn(SECRET, trace)
                # There was no HTTP response: the status stays empty.
                self.assertIsNone(ctx.exception.status)

    def test_health_answers_no_instead_of_raising(self):
        self.assertFalse(GatewayClient(self.url, SECRET + "\n", timeout=5).health())

    def test_the_cycle_fails_without_the_key_in_the_log_or_in_the_summary(self):
        settings = Settings(litellm_url=self.url, master_key=SECRET + "\n", validate_credentials=False)
        with self.assertLogs(get_logger(), level="ERROR") as record:
            digest = SyncEngine(settings).sync_all()
        self.assertFalse(digest["success"])
        self.assertNotIn(SECRET, json.dumps(digest, ensure_ascii=False))
        self.assertNotIn(SECRET, "\n".join(record.output))
        # It is a read that failed with its cause stated, not an "unexpected" error.
        self.assertTrue(any("LITELLM_MASTER_KEY" in error for error in digest["errors"]), digest["errors"])
        self.assertNotIn("unexpected error", "\n".join(record.output))
        # No request went out with the broken header.
        self.assertEqual(FakeProxy.received, [])


class TestStartupWithKeyContainingLineBreak(unittest.TestCase):
    def test_from_env_names_the_variable_and_never_the_value(self):
        for key in (SECRET + "\n", SECRET + "\r\n", "a\nb" + SECRET):
            with self.subTest(key=repr(key)):
                with patch.dict(os.environ, {"LITELLM_MASTER_KEY": key}, clear=True):
                    with self.assertRaises(ValueError) as ctx:
                        Settings.from_env()
                self.assertIn("LITELLM_MASTER_KEY", str(ctx.exception))
                self.assertNotIn(SECRET, str(ctx.exception))

    def test_a_key_without_a_line_break_is_read_as_it_came(self):
        for key in (SECRET, " " + SECRET + " ", ""):
            with self.subTest(key=repr(key)):
                with patch.dict(os.environ, {"LITELLM_MASTER_KEY": key}, clear=True):
                    self.assertEqual(Settings.from_env().master_key, key)

    def test_the_command_line_refuses_to_start_in_every_mode(self):
        for mode in ((), ("--once",), ("--status",)):
            with self.subTest(mode=mode):
                output, error = io.StringIO(), io.StringIO()
                with TemporaryDirectory() as data:
                    env = {
                        "DATA_DIR": data,
                        "LITELLM_URL": "http://127.0.0.1:9",
                        "LITELLM_MASTER_KEY": SECRET + "\n",
                    }
                    with patch.dict(os.environ, env, clear=True), \
                            patch("sys.argv", ["litellmrtksync", *mode]), \
                            patch("litellm_rtksync.cli.run_daemon") as daemon, \
                            patch("litellm_rtksync.cli.SyncEngine") as engine:
                        with redirect_stdout(output), redirect_stderr(error), \
                                self.assertRaises(SystemExit) as result:
                            main()
                    daemon.assert_not_called()
                    engine.assert_not_called()
                    self.assertEqual(os.listdir(data), [])
                self.assertEqual(result.exception.code, 2)
                self.assertIn("[ERROR] Invalid configuration: LITELLM_MASTER_KEY", error.getvalue())
                self.assertNotIn(SECRET, output.getvalue() + error.getvalue())
                self.assertNotIn("Traceback", error.getvalue())


if __name__ == "__main__":
    unittest.main()
