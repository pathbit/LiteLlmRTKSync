"""Every variable a compose file requires has to exist in .env.example.

The documented flow is `cp .env.example .env`, fill it in and bring the stack up.
If compose uses a variable the example does not mention, that flow produces an
incomplete `.env`: either the stack refuses to start with `variable is not set`,
or — worse — it starts with a silent default nobody chose.

That is exactly what happened with the dashboard: the test compose did not pass
`DASHBOARD_PASSWORD`, and there was no way to set the password through `.env`.
"""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ${VAR}, ${VAR:-default}, ${VAR:?message}
RX_USAGE = re.compile(r"\$\{([A-Z][A-Z0-9_]*)[:}?-]")
RX_DECLARATION = re.compile(r"^\s*#?\s*([A-Z][A-Z0-9_]*)=", re.M)


def composes():
    for name in os.listdir(ROOT):
        if name.startswith("docker-compose") and name.endswith((".yml", ".yaml")):
            yield os.path.join(ROOT, name)


def declared_in_example():
    path = os.path.join(ROOT, ".env.example")
    with open(path, encoding="utf-8") as f:
        return set(RX_DECLARATION.findall(f.read()))


class TestEnvExampleCoversComposes(unittest.TestCase):
    def test_every_variable_a_compose_needs_exists_in_the_example(self):
        declared_vars = declared_in_example()
        missing_vars = {}
        for c in composes():
            with open(c, encoding="utf-8") as f:
                used = set(RX_USAGE.findall(f.read()))
            absent = sorted(used - declared_vars - {"HOME", "PWD", "USER"})
            if absent:
                missing_vars[os.path.basename(c)] = absent
        self.assertEqual(
            missing_vars,
            {},
            "variables required by a compose file and missing from .env.example: " + str(missing_vars),
        )

    def test_the_panel_credentials_are_offered_by_the_example(self):
        # The way into the dashboard has to be in the example, or whoever copies the
        # file never finds out that these variables exist.
        declared_vars = declared_in_example()
        for v in ("DASHBOARD_USER", "DASHBOARD_PASSWORD"):
            self.assertIn(v, declared_vars, f"{v} has to appear in .env.example")


class TestRecoveryCredential(unittest.TestCase):
    def test_the_example_forwards_it(self):
        with open(os.path.join(ROOT, "docker-compose.example.yml"), encoding="utf-8") as f:
            self.assertIn("- DASHBOARD_RECOVERY_HASH=${DASHBOARD_RECOVERY_HASH:-}", f.read())


class TestHeadroomImage(unittest.TestCase):
    def test_the_example_pins_the_measured_headroom_release(self):
        with open(os.path.join(ROOT, "docker-compose.example.yml"), encoding="utf-8") as f:
            self.assertIn("image: ghcr.io/headroomlabs-ai/headroom:0.46.0", f.read())


class TestLinesWithoutEffect(unittest.TestCase):
    def test_the_composes_do_not_set_what_9router_ignores(self):
        # On 9Router 0.6.5 these two variables change no response at all, and
        # "=false" reads as login and key turned off.
        for c in composes():
            with open(c, encoding="utf-8") as f:
                text = f.read()
            self.assertNotRegex(text, r"(?m)^\s*- REQUIRE_(LOGIN|API_KEY)=", os.path.basename(c))


    def test_the_bundled_router_is_the_measured_version(self):
        with open(os.path.join(ROOT, "docker-compose.example.yml"), encoding="utf-8") as f:
            self.assertEqual(re.findall(r"image: (decolua/9router\S*)", f.read()), ["decolua/9router:0.6.5"])


class TestRemoteAccessProfiles(unittest.TestCase):
    def _texts(self):
        for c in composes():
            with open(c, encoding="utf-8") as f:
                yield os.path.basename(c), f.read()

    def test_the_tunnel_token_is_not_on_the_command_line(self):
        for name, text in self._texts():
            self.assertNotIn("--token", text, name)
            if "cloudflare/cloudflared" in text:
                self.assertIn("- TUNNEL_TOKEN=${TUNNEL_TOKEN:-}", text, name)

    def test_a_tailnet_serve_config_comes_with_its_file(self):
        # containerboot exits if the TS_SERVE_CONFIG folder does not exist.
        for name, text in self._texts():
            if re.search(r"(?m)^\s*- TS_SERVE_CONFIG=", text):
                self.assertRegex(text, r"(?m)^\s*- [^#\n]*:/config(/|:|$)", name)


class TestHeadroomProfile(unittest.TestCase):
    """Measured on headroom v0.46.0: the image ignores UPSTREAM_URL and PORT."""

    def test_the_service_gets_the_variables_the_image_reads(self):
        with open(os.path.join(ROOT, "docker-compose.example.yml"), encoding="utf-8") as f:
            text = f.read()
        service = re.search(r"(?ms)^  [\w-]*-headroom:\n(.*?)(?=^\S|^  [\w-]+:\n|\Z)", text).group(1)
        for line in (
            # Without this the image only listens on its own loopback; listening openly is
            # acceptable because the host publishes it only on 127.0.0.1.
            "- HEADROOM_HOST=0.0.0.0",
            "- HEADROOM_ALLOW_UNAUTHENTICATED_BIND=1",
            '- "127.0.0.1:8787:8787"',
            # Without these the traffic goes straight to the providers.
            "- OPENAI_TARGET_API_URL=http://litellmrtk-router:4000",
            "- ANTHROPIC_TARGET_API_URL=http://litellmrtk-router:4000",
            "- HEADROOM_BEACON=off",
        ):
            self.assertIn(line, service)
        self.assertNotIn("UPSTREAM_URL", service)


if __name__ == "__main__":
    unittest.main()
