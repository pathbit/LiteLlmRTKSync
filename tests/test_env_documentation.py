"""The .env.example has to cover every variable the code really reads.

Outdated documentation is not a detail: whoever deploys copies the example, does
not read the code. A variable the program consults and the example does not
mention is an option that exists only for someone who read the source -- and that
is exactly what the user found when opening the file.

This test compares the two sets and fails naming the difference, so the drift
shows up in CI instead of showing up in production.
"""

import pathlib
import re
import unittest

import litellm_rtksync

PACKAGE_ROOT = pathlib.Path(litellm_rtksync.__file__).parent
REPO_ROOT = PACKAGE_ROOT.parent.parent
ENV_EXAMPLE = REPO_ROOT / ".env.example"

# Variables of the test stack (docker-compose.test.yml), read by Postgres and by
# LiteLLM itself -- not by this program.
#
# The provider keys fall into the same category: what reads them is the test
# bench (tools/seed_test_bench.py), which runs outside the package, and the proxy,
# when the operator adds them to compose. The synchronizer never reads them --
# and must not: it reports where the credential comes from, never what it is.
GATEWAY_NAMES = {
    "POSTGRES_PASSWORD",
    "LITELLM_SALT_KEY",
    "LITELLM_UI_PASSWORD",
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "MISTRAL_API_KEY",
    "OPENROUTER_API_KEY",
}

# Read by COMPOSE, not by the Python code: they feed the optional remote access
# services (profiles `tunnel` and `tailnet`) and the 9Router of this stack
# (`litellmrtk-9router`, the gateway the proxy chains to). They have to be
# announced in the example -- that is where the operator finds out they exist --
# but no os.environ here looks for them, and that is what the scan above measures.
#
# INITIAL_PASSWORD and JWT_SECRET are required in compose (`:?`): without them the
# stack refuses to start. They stay out of the Python code because what consumes
# them is the gateway container, not the synchronizer.
COMPOSE_NAMES = {"ENABLE_SAML", "TUNNEL_TOKEN", "TS_AUTHKEY", "INITIAL_PASSWORD", "JWT_SECRET"}

# Credentials that this proxy PRESENTS to the sibling gateways (9Router and
# OmniRoute) when it uses one of them as a provider. Same category as the
# provider keys above, and for the same reason: what reads them is the
# `tools/register_gateways.py` tool, which runs outside the package and hands
# them to the proxy once, as a named credential. The synchronizer never reads
# them -- it reports where the credential comes from, never what it is.
FROM_SIBLING_GATEWAYS = {"NINEROUTER_API_KEY", "OMNIROUTE_API_KEY"}

ENV_READ = re.compile(r'os\.(?:environ\.get|getenv)\(\s*["\']([A-Z0-9_]+)["\']')
ENV_INDEX = re.compile(r'os\.environ\[\s*["\']([A-Z0-9_]+)["\']')
# The config does not call os.environ directly everywhere: it goes through
# helpers that do the type conversion. Without seeing those calls, the test would
# report as "documented and not read" every variable that goes through them.
HELPERS = re.compile(r'\b_(?:flag|optional_int|optional_float)\(\s*["\']([A-Z0-9_]+)["\']')
DECLARATION = re.compile(r'^#?\s*([A-Z0-9_]+)=', re.M)


def read_vars():
    found_vars = set()
    for path in PACKAGE_ROOT.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        found_vars |= set(ENV_READ.findall(text))
        found_vars |= set(ENV_INDEX.findall(text))
        found_vars |= set(HELPERS.findall(text))
    return found_vars


def documented_vars():
    return set(DECLARATION.findall(ENV_EXAMPLE.read_text(encoding="utf-8")))


class TestEnvDocumentation(unittest.TestCase):
    def test_the_example_file_exists(self):
        self.assertTrue(ENV_EXAMPLE.is_file(), f"esperado em {ENV_EXAMPLE}")

    def test_every_variable_the_code_reads_is_documented(self):
        missing_vars = sorted(read_vars() - documented_vars())
        self.assertEqual(
            missing_vars, [],
            "variaveis lidas pelo codigo e ausentes do .env.example: " + ", ".join(missing_vars),
        )

    def test_the_example_documents_nothing_the_code_ignores(self):
        extra_vars = sorted(
            documented_vars() - read_vars()
            - GATEWAY_NAMES - COMPOSE_NAMES - FROM_SIBLING_GATEWAYS
        )
        self.assertEqual(
            extra_vars, [],
            "variaveis no .env.example que programa nenhum le: " + ", ".join(extra_vars),
        )

    def test_the_example_carries_no_credential_value(self):
        """A value published in an example file is a public credential."""
        text = ENV_EXAMPLE.read_text(encoding="utf-8")
        suspects = re.findall(
            r'^(?!#)\s*([A-Z0-9_]*(?:PASSWORD|SECRET|TOKEN|KEY)[A-Z0-9_]*)=(.+)$',
            text, re.M,
        )
        # A switch is not a secret: a name that matches KEY only because it contains the
        # word, and whose value is on/off, says what the program should do -- not what
        # the key is. Without this exception the test would report any such switch as a
        # published credential as soon as it showed up in the example.
        SWITCHES = {"true", "false", "0", "1", "yes", "no", "on", "off"}
        with_value = [
            f"{name}={value.strip()}"
            for name, value in suspects
            if value.strip() and value.strip().lower() not in SWITCHES
        ]
        self.assertEqual(with_value, [], "campo de segredo preenchido no exemplo: " + ", ".join(with_value))


if __name__ == "__main__":
    unittest.main()
