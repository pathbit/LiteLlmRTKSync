"""A identidade mora em UM arquivo, e este teste é o que torna a frase verdadeira.

Os três sincronizadores são a mesma aplicação com cor, nome, logo e gateway
diferentes. Isso só se sustenta se o que difere estiver todo num lugar: enquanto
"9Router" aparecer em vinte e três arquivos, qualquer convergência é uma
promessa, e não um fato verificável.

Este teste roda SOZINHO -- não precisa dos irmãos ao lado. É ele que impede a
divergência de voltar por baixo de `test_siblings_identical.py`: uma cor
reintroduzida em `render.py` quebraria a comparação nos três repositórios ao
mesmo tempo, e a saída mais fácil seria reintroduzi-la nos três. Aqui a
reintrodução reprova sozinha, no repositório que a cometeu.

A lista de arquivos isentos está vazia de propósito. Se algum dia precisar de
uma exceção, ela vira constante nomeada aqui em cima, com o motivo escrito ao
lado -- para aparecer no diff de quem a criou.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
# O pacote é o único diretório sob src/ que declara identidade: descobri-lo em
# vez de escrever o nome mantém este teste igual nos três repositórios.
PACKAGE_DIR = next(
    p for p in sorted((ROOT / "src").iterdir()) if (p / "identity.py").is_file()
)

# O único arquivo autorizado a escrever identidade literal.
BOUNDARY_MODULE = "identity.py"

# Nenhum arquivo isento. Uma lista vazia é uma afirmação, não um esquecimento.
EXEMPT: tuple = ()

# A única cor que pode ser escrita fora de `identity.py`, e o motivo: ela é
# ESTRUTURAL, não identidade. Os três painéis declaram exatamente este valor
# para `--text`, e `test_visual_identity.py` cobra isso. Se ela mudasse num
# painel só, quem reprovaria seria aquele teste, não este. Está nomeada aqui
# para aparecer no diff de quem um dia quiser uma segunda exceção.
STRUCTURAL_COLORS = {"#e6e8ee"}

FORBIDDEN_NAMES = [
    (re.compile(r"#[0-9a-fA-F]{6}\b"), "cor fora de identity.py"),
    (re.compile(r"9RTKSync|OmniRT[Kk]Sync|LiteLlmRTKSync"), "nome de produto literal"),
    (re.compile(r"9Router|OmniRoute|LiteLLM"), "nome de gateway literal"),
    (re.compile(r"9rtk-|omnirtk-|litellmrtk-"), "prefixo de container literal"),
    (
        re.compile(r"bi-lightning-charge-fill|bi-signpost-split-fill|bi-speedometer2"),
        "ícone do produto literal",
    ),
]


def package_files():
    for path in sorted(PACKAGE_DIR.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        relative = path.relative_to(PACKAGE_DIR).as_posix()
        if relative == BOUNDARY_MODULE or relative in EXEMPT:
            continue
        yield relative, path


class IdentityStaysInItsFile(unittest.TestCase):
    def test_no_module_hardcodes_identity(self):
        finding_count = []
        for relative, path in package_files():
            for number, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), 1
            ):
                without_structural = line
                for color in STRUCTURAL_COLORS:
                    without_structural = without_structural.replace(color, "")
                for default, reason in FORBIDDEN_NAMES:
                    if default.search(without_structural):
                        finding_count.append(f"{relative}:{number}  {reason}  ->  {line.strip()[:110]}")
        self.assertEqual(
            finding_count,
            [],
            "identidade fora de identity.py (importe de lá em vez de escrever):\n"
            + "\n".join(finding_count),
        )

    def test_the_boundary_exists_and_imports_nothing_from_the_package(self):
        """Sem import interno, ou o arquivo que todos importam vira um ciclo."""
        source = (PACKAGE_DIR / BOUNDARY_MODULE).read_text(encoding="utf-8")
        internal_imports = [
            line
            for line in source.splitlines()
            if re.match(r"\s*(from\s+\.|import\s+\.)", line)
        ]
        self.assertEqual(internal_imports, [], f"identity.py não pode importar do pacote: {internal_imports}")


if __name__ == "__main__":
    unittest.main()
