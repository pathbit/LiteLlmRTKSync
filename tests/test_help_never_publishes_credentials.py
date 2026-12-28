"""O texto de --help não pode anunciar credencial de fábrica.

O repositório já garantia que a tela não mostra "admin / pathbit"
(test_web_security), mas o `--help` ficou de fora da guarda e continuava
imprimindo "(padrão: pathbit)" -- em arquivo versionado, numa linha que todo
operador lê antes de subir o serviço. Uma senha de fábrica anunciada vira a
senha real de toda instalação que copiou e colou.

Agravante do caso original: o valor também era falso. O padrão real é string
vazia, e o painel gera uma credencial de recuperação no primeiro boot.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SOURCE_DIR = ROOT / "src" / "litellm_rtksync"

# Senhas de fábrica conhecidas dos gateways que este projeto acompanha. A senha
# REAL da instalação não entra aqui: ela é lida do .env em tempo de execução,
# logo abaixo. A primeira versão deste arquivo trazia o valor real escrito à
# mão -- um teste criado para impedir credencial em arquivo versionado
# carregando uma, que é o tipo de ironia que passa despercebida por meses.
FACTORY_CREDENTIALS = ("pathbit", "123456", "changeme", "admin123")


def real_passwords_of_this_install():
    """Lê do .env (gitignored) o que NUNCA pode aparecer em arquivo versionado.

    Mais forte do que uma lista fixa: protege a senha que o operador escolheu,
    qualquer que seja ela, e não só as que alguém lembrou de escrever aqui.
    """
    env = ROOT / ".env"
    if not env.exists():
        return set()
    found_values = set()
    for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        # Só o que é credencial, e só se for específico o bastante para uma
        # busca não dar falso positivo em texto comum.
        if len(value) >= 8 and any(
            mark in key.upper()
            for mark in ("PASSWORD", "SECRET", "TOKEN", "KEY", "PASSWD")
        ):
            found_values.add(value)
    return found_values


class HelpNeverPublishesCredentials(unittest.TestCase):
    def test_no_help_text_quotes_a_factory_credential(self):
        finding_count = []
        for file_path in sorted(SOURCE_DIR.rglob("*.py")):
            for number, line in enumerate(file_path.read_text(encoding="utf-8").splitlines(), 1):
                if "help=" not in line and "add_argument" not in line:
                    continue
                for value in FACTORY_CREDENTIALS:
                    if re.search(rf"\b{re.escape(value)}\b", line, re.IGNORECASE):
                        finding_count.append(f"{file_path.relative_to(ROOT)}:{number}: {line.strip()[:90]}")
        self.assertEqual(
            finding_count,
            [],
            "texto de ajuda anunciando credencial:\n  " + "\n  ".join(finding_count),
        )

    def test_the_default_password_in_code_stays_empty(self):
        """Se alguém reintroduzir um padrão, o texto de ajuda volta a mentir."""
        config = (SOURCE_DIR / "config.py").read_text(encoding="utf-8")
        self.assertRegex(
            config,
            r'dashboard_password:\s*str\s*=\s*""',
            "o padrão tem de ser vazio: qualquer valor aqui é credencial de fábrica",
        )


    def test_no_real_password_appears_in_a_tracked_file(self):
        """A senha escolhida pelo operador não pode estar em lugar nenhum do repo.

        Varre o que o git rastreia -- não o disco -- porque é o que sai daqui
        quando alguém clona ou publica.
        """
        import subprocess

        passwords = real_passwords_of_this_install()
        if not passwords:
            self.skipTest("sem .env nesta máquina: nada a comparar")

        try:
            output = subprocess.run(
                ["git", "-C", str(ROOT), "ls-files"],
                capture_output=True,
                text=True,
                check=True,
            )
        except (FileNotFoundError, subprocess.CalledProcessError):
            # O contêiner de teste do LiteLlm não traz git. Sem a lista do que
            # é rastreado, a varredura mediria o disco -- onde o .env mora de
            # propósito -- e acusaria justamente o arquivo que deve conter a
            # senha. Pular é mais honesto do que medir a coisa errada.
            self.skipTest("git indisponível: não dá para saber o que é versionado")
        tracked = output.stdout.split()

        finding_count = []
        for relative in tracked:
            path = ROOT / relative
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except (OSError, UnicodeDecodeError):
                continue
            for password in passwords:
                if password in text:
                    finding_count.append(f"{relative}: contém uma credencial do .env")
        self.assertEqual(finding_count, [], "credencial real em arquivo versionado:\n  " + "\n  ".join(finding_count))


if __name__ == "__main__":
    unittest.main()
