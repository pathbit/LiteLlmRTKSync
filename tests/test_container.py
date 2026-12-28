"""Docker image validation for LiteLlmRTKSync using Testcontainers.

Makes sure the built Docker image:
1. Starts without failures with the default configuration.
2. Exposes the web dashboard on port 9090.
3. Answers HTTP requests on /login with status 200 and a valid HTML page.
4. Answers on the /healthz endpoint with the documented header and body.
5. Runs the CLI (litellmrtksync --help) successfully inside the container.
"""

from contextlib import closing
import os
import sys
import time
import unittest
from unittest.mock import patch
import urllib.request
import urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DOCKER_IMAGE = "litellmrtksync:test"


class TestLiteLlmRTKSyncContainer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        requested_image = os.environ.get("TEST_DOCKER_IMAGE")
        cls.image = requested_image if requested_image is not None else DEFAULT_DOCKER_IMAGE
        try:
            import docker
            from testcontainers.core.container import DockerContainer

            cls.container_type = DockerContainer
            if not cls.image.strip():
                raise ValueError("TEST_DOCKER_IMAGE must name a locally available image")
            with closing(docker.from_env()) as client:
                client.ping()
                try:
                    client.images.get(cls.image)
                except docker.errors.ImageNotFound:
                    if requested_image is not None:
                        raise
                    client.images.build(path=ROOT, tag=cls.image, rm=True)
        except Exception as error:
            message = f"Docker test setup failed for {cls.image!r}: {error}"
            if requested_image is not None:
                raise RuntimeError(message) from error
            raise unittest.SkipTest(message) from error

    def test_container_web_dashboard_and_cli(self):
        candidate = self.container_type(self.image).with_exposed_ports(9090)
        candidate.with_env("LITELLM_URL", "http://127.0.0.1:1")
        candidate.with_env("CREDENTIAL_CHECK_ENABLED", "0")
        with candidate as container:
            host = container.get_container_host_ip()
            port = container.get_exposed_port(9090)
            url_login = f"http://{host}:{port}/login"
            url_healthz = f"http://{host}:{port}/healthz"

            # 1. Waits for the web server to accept connections (up to 15s)
            connected = False
            last_error = None
            for _ in range(15):
                time.sleep(1)
                try:
                    with urllib.request.urlopen(url_login, timeout=2) as resp:
                        if resp.status == 200:
                            connected = True
                            break
                except Exception as e:
                    last_error = e

            self.assertTrue(connected, f"Não foi possível conectar ao dashboard web na porta {port}: {last_error}")

            # 2. Checks the response of the /login endpoint
            with urllib.request.urlopen(url_login, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                headers = dict(resp.getheaders())
                self.assertIn("text/html", headers.get("Content-Type", ""))
                body = resp.read().decode("utf-8")
                self.assertIn("LiteLlmRTKSync", body)
                self.assertIn("<!DOCTYPE html>", body)

            # 3. Checks the response of the /healthz endpoint
            try:
                with urllib.request.urlopen(url_healthz, timeout=5) as resp:
                    status_healthz = resp.status
                    healthz_body = resp.read().decode("utf-8")
                    server_header = resp.headers.get("Server", "")
            except urllib.error.HTTPError as e:
                with e:
                    status_healthz = e.code
                    healthz_body = e.read().decode("utf-8")
                    server_header = e.headers.get("Server", "")

            self.assertEqual(status_healthz, 503)
            self.assertEqual(server_header, "LiteLlmRTKSync")
            self.assertIn("LITELLM_UNREACHABLE", healthz_body)

            # 4. Checks that the CLI runs inside the container
            exit_code, output = container.exec(["litellmrtksync", "--help"])
            self.assertEqual(exit_code, 0, f"Comando litellmrtksync --help falhou com código {exit_code}: {output}")
            output_text = output.decode("utf-8")
            self.assertIn("litellmrtksync", output_text.lower())
            self.assertIn("--daemon", output_text)


class ContainerPrerequisiteTests(unittest.TestCase):
    def test_optional_run_can_skip_missing_dependencies(self):
        with patch.dict(os.environ, clear=True), patch.dict(sys.modules, {"docker": None}):
            with self.assertRaises(unittest.SkipTest):
                TestLiteLlmRTKSyncContainer.setUpClass()

    def test_requested_image_cannot_skip_missing_dependencies(self):
        with patch.dict(os.environ, {"TEST_DOCKER_IMAGE": "candidate:test"}), patch.dict(sys.modules, {"docker": None}):
            with self.assertRaisesRegex(RuntimeError, "candidate:test"):
                TestLiteLlmRTKSyncContainer.setUpClass()


if __name__ == "__main__":
    unittest.main()
