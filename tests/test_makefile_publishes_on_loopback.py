"""Todo mapeamento de porta do Makefile tem de publicar só no loopback.

O painel lê o banco do gateway e mostra a saúde das credenciais -- a wiki manda
manter a porta dele em `127.0.0.1`, e todos os composes fazem isso. Quem
escapava era o Makefile: `-p 9093:9090` publica em TODA interface, o Wi-Fi do
café, a VLAN do escritório. O teste de portas existente varre apenas
`docker-compose*.yml` e `*.md`, então essa divergência sobreviveu até alguém
achar no olho. Esta guarda fecha o buraco.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAKEFILE = ROOT / "Makefile"

# -p [IP:]HOSTPORT:CONTAINERPORT
PORT_MAPPING = re.compile(r"-p\s+(?:(\S+):)?(\d+):(\d+)")


class MakefilePublishesOnLoopback(unittest.TestCase):
    def test_every_port_mapping_binds_to_loopback(self):
        self.assertTrue(MAKEFILE.exists(), "o repositório precisa de um Makefile")
        finding_count = []
        for number, line in enumerate(MAKEFILE.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            for ip, host, _container_port in PORT_MAPPING.findall(line):
                if ip not in ("127.0.0.1", "localhost"):
                    finding_count.append(f"Makefile:{number}: -p {ip or '<sem ip>'}{'' if ip else ''}{host}:… publica em toda interface")
        self.assertEqual(
            finding_count,
            [],
            "prenda no loopback (-p 127.0.0.1:PORTA:…):\n  " + "\n  ".join(finding_count),
        )

    def test_dashboard_port_is_this_repositorys(self):
        """Publicar na porta do irmão mostra este painel no endereço do outro produto."""
        text = MAKEFILE.read_text(encoding="utf-8")
        for ip, host, container_port in PORT_MAPPING.findall(text):
            if container_port == "9090":
                self.assertEqual(
                    host,
                    "9093",
                    f"o painel deste repositório é a porta 9093, não a {host}",
                )


if __name__ == "__main__":
    unittest.main()
