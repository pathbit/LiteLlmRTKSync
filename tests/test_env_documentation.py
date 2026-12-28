"""O .env.example precisa cobrir toda variavel que o codigo realmente le.

Documentacao defasada nao e detalhe: quem implanta copia o exemplo, nao le o
codigo. Uma variavel que o programa consulta e o exemplo nao cita e uma opcao
que so existe para quem leu a fonte -- e foi exatamente o que o usuario
encontrou ao abrir o arquivo.

Este teste compara os dois conjuntos e falha nomeando a diferenca, entao a
defasagem aparece no CI em vez de aparecer em producao.
"""

import pathlib
import re
import unittest

import litellm_rtksync

PACKAGE_ROOT = pathlib.Path(litellm_rtksync.__file__).parent
REPO_ROOT = PACKAGE_ROOT.parent.parent
ENV_EXAMPLE = REPO_ROOT / ".env.example"

# Variaveis da stack de teste (docker-compose.test.yml), lidas pelo Postgres e
# pelo proprio LiteLLM -- nao por este programa.
#
# As chaves de provedor entram na mesma categoria: quem as le e a bancada de
# teste (tools/seed_test_bench.py), que roda fora do pacote, e o proxy, quando o
# operador as acrescenta ao compose. O sincronizador nunca as le -- e nao deve:
# ele relata de onde vem a credencial, nunca qual e ela.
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

# Lidas pelo COMPOSE, não pelo código Python: alimentam os serviços opcionais de
# acesso remoto (perfis `tunel` e `tailnet`) e o 9Router desta stack
# (`litellmrtk-9router`, o gateway para onde o proxy encadeia). Precisam estar
# anunciadas no exemplo -- é lá que o operador descobre que existem -- mas
# nenhum os.environ daqui as procura, e é isso que a varredura acima mede.
#
# INITIAL_PASSWORD e JWT_SECRET são obrigatórias no compose (`:?`): sem elas a
# stack recusa subir. Continuam fora do código Python porque quem as consome é
# o container do gateway, não o sincronizador.
COMPOSE_NAMES = {"ENABLE_SAML", "TUNNEL_TOKEN", "TS_AUTHKEY", "INITIAL_PASSWORD", "JWT_SECRET"}

# Credenciais que este proxy APRESENTA aos gateways irmaos (9Router e
# OmniRoute) quando usa um deles como provedor. Mesma categoria das chaves de
# provedor acima, e pelo mesmo motivo: quem as le e a ferramenta de
# `tools/register_gateways.py`, que roda fora do pacote e as entrega ao proxy
# uma unica vez como credencial nomeada. O sincronizador nunca as le -- ele
# relata de onde vem a credencial, nunca qual e ela.
FROM_SIBLING_GATEWAYS = {"NINEROUTER_API_KEY", "OMNIROUTE_API_KEY"}

ENV_READ = re.compile(r'os\.(?:environ\.get|getenv)\(\s*["\']([A-Z0-9_]+)["\']')
ENV_INDEX = re.compile(r'os\.environ\[\s*["\']([A-Z0-9_]+)["\']')
# O config nao chama os.environ diretamente em todo lugar: ele passa por
# auxiliares que fazem a conversao de tipo. Sem enxergar essas chamadas, o teste
# acusaria como "documentada e nao lida" toda variavel que passa por elas.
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
        """Valor publicado em arquivo de exemplo e credencial publica."""
        text = ENV_EXAMPLE.read_text(encoding="utf-8")
        suspects = re.findall(
            r'^(?!#)\s*([A-Z0-9_]*(?:PASSWORD|SECRET|TOKEN|KEY)[A-Z0-9_]*)=(.+)$',
            text, re.M,
        )
        # Interruptor nao e segredo: um nome que casa com KEY so por conter a
        # palavra, e cujo valor e liga/desliga, diz o que o programa deve fazer
        # -- nao qual e a chave. Sem esta excecao o teste acusaria de credencial
        # publicada qualquer interruptor assim que ele aparecesse no exemplo.
        SWITCHES = {"true", "false", "0", "1", "yes", "no", "on", "off"}
        with_value = [
            f"{name}={value.strip()}"
            for name, value in suspects
            if value.strip() and value.strip().lower() not in SWITCHES
        ]
        self.assertEqual(with_value, [], "campo de segredo preenchido no exemplo: " + ", ".join(with_value))


if __name__ == "__main__":
    unittest.main()
