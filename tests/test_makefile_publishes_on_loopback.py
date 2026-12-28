"""Every port mapping in the Makefile must publish on loopback only.

The dashboard reads the gateway database and shows the health of the credentials
-- the wiki says to keep its port on `127.0.0.1`, and every compose file does.
What got away was the Makefile: `-p 9093:9090` publishes on EVERY interface, the
café Wi-Fi, the office VLAN. The existing port test only scans
`docker-compose*.yml` and `*.md`, so this divergence survived until someone
spotted it by eye. This guard closes the hole.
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
        self.assertTrue(MAKEFILE.exists(), "the repository needs a Makefile")
        finding_count = []
        for number, line in enumerate(MAKEFILE.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            for ip, host, _container_port in PORT_MAPPING.findall(line):
                if ip not in ("127.0.0.1", "localhost"):
                    finding_count.append(f"Makefile:{number}: -p {ip or '<no ip>'}{'' if ip else ''}{host}:… publishes on every interface")
        self.assertEqual(
            finding_count,
            [],
            "bind it to loopback (-p 127.0.0.1:PORT:…):\n  " + "\n  ".join(finding_count),
        )

    def test_dashboard_port_is_this_repositorys(self):
        """Publishing on the sibling's port shows this dashboard at the other product's address."""
        text = MAKEFILE.read_text(encoding="utf-8")
        for ip, host, container_port in PORT_MAPPING.findall(text):
            if container_port == "9090":
                self.assertEqual(
                    host,
                    "9093",
                    f"the dashboard of this repository is port 9093, not {host}",
                )


if __name__ == "__main__":
    unittest.main()
