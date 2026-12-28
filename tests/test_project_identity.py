"""Este projeto nasceu portando código dos irmãos, e sobrou identidade deles.

O log deste sincronizador se chamava `omnirtksync.log`, o logger respondia por
`omnirtksync` e o diretório de fallback era `~/.omnirtksync/logs` — tudo
copiado do OmniRTKSync e nunca renomeado. Nada disso quebra teste nem aparece
em revisão: aparece quando alguém procura o log deste serviço e encontra o nome
do outro, ou pior, quando os dois rodam na mesma máquina, apontam para o mesmo
`~/.omnirtksync/logs` e escrevem no mesmo arquivo.

A prosa que compara este projeto com os irmãos é bem-vinda e continua valendo —
o que não pode é um **identificador** deste projeto carregar o nome do outro.
"""

import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE_DIR = os.path.join(ROOT, "src", "litellm_rtksync")

# Nome de outro projeto usado como identificador: arquivo, logger, diretório.
SUSPECTS = re.compile(
    r"""(?ix)
    (["'][^"']*\b(?:omni|nine)rtksync[^"']*["'])   # string com o nome do irmão
    """
)


def python_files():
    for folder, dirs, files in os.walk(SOURCE_DIR):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for a in files:
            if a.endswith(".py"):
                yield os.path.join(folder, a)


class TestNoForeignProjectIdentifiers(unittest.TestCase):
    def test_no_sibling_name_is_used_as_an_identifier(self):
        finding_count = []
        for path in python_files():
            with open(path, encoding="utf-8") as f:
                for n, line in enumerate(f, 1):
                    for snippet in SUSPECTS.findall(line):
                        finding_count.append(f"{os.path.relpath(path, ROOT)}:{n}  {snippet}")
        self.assertEqual(
            finding_count,
            [],
            "identificador com o nome de outro projeto:\n  " + "\n  ".join(finding_count),
        )

    def test_the_log_file_carries_this_project_name(self):
        from litellm_rtksync.logs import LOG_FILE_NAME

        self.assertEqual(LOG_FILE_NAME, "litellmrtksync.log")

    def test_the_fallback_directory_is_this_project_s(self):
        """O diretório de reserva carrega o apelido DESTE produto, não o do irmão.

        Confere o valor resolvido, e não o texto do módulo: desde o cânone o
        apelido vem de `identity.py`, então o literal já não aparece em
        `logs.py` — e um teste que procurasse o literal passaria a reprovar
        justamente a correção que o fez sumir.
        """
        import os

        from litellm_rtksync import logs

        # Sem LOG_DIR e sem banco, o destino é o home do usuário.
        previous = os.environ.pop("LOG_DIR", None)
        try:
            target = logs.resolve_log_dir()
        finally:
            if previous is not None:
                os.environ["LOG_DIR"] = previous
        self.assertIn(".litellmrtksync", target)


if __name__ == "__main__":
    unittest.main()
