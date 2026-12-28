"""O produto lê data de um jeito só.

Havia dois leitores para o mesmo campo. `models.to_epoch_ms` lia carimbo ISO sem
fuso como UTC -- que é como os gateways gravam -- e
`normalizer.parse_iso_or_str_to_ms` deixava o Python assumir o fuso da máquina.
Nesta máquina (-03) isso dava três horas de diferença para o mesmo texto.

Não era diferença acadêmica: o normalizer é quem decide APAGAR a trava de rate
limit quando ela venceu, e o models é quem decide MOSTRAR `rate_limited` na
tela. Com leitores que discordam, o painel podia desenhar uma trava que o
próprio sincronizador já tinha considerado vencida -- ou pior, o sincronizador
apagar uma trava que ainda valia.

Nenhum teste cobria isso, e foi um cético lendo o diff que percebeu. Este teste
existe para que os dois não voltem a divergir: qualquer carimbo tem de valer o
mesmo instante para os dois módulos.
"""

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))


def package_name():
    origin = os.path.join(ROOT, "src")
    for name in sorted(os.listdir(origin)):
        if os.path.isfile(os.path.join(origin, name, "identity.py")):
            return name
    raise AssertionError("este repositório não tem src/<pacote>/identity.py")


PACKAGE_DIR = package_name()

# Os formatos que os gateways realmente gravam, incluindo os tortos que deram
# origem a esta família de projetos.
STAMPS = (
    "2026-09-12T15:20:22",            # ISO sem fuso -- o caso que divergia
    "2026-09-12T15:20:22Z",           # ISO em UTC explícito
    "2026-09-12T15:20:22.336Z",       # com milissegundos
    "2026-09-12T15:20:22+00:00",      # deslocamento explícito
    "1789226422000",                  # epoch em ms, gravado como TEXTO
    1789226422000,                    # epoch em ms, numérico
    1789226422,                       # epoch em segundos
    "",                               # vazio
    None,                             # ausente
)


class BothModulesReadTheSameDate(unittest.TestCase):
    def setUp(self):
        from importlib import import_module
        self.models = import_module(f"{PACKAGE_DIR}.models")
        try:
            self.normalizer = import_module(f"{PACKAGE_DIR}.normalizer")
        except ModuleNotFoundError:
            self.skipTest("este produto não tem normalizer.py")
        # O nome da função difere entre os irmãos; o que importa é o critério.
        self.read_from_normalizer = getattr(self.normalizer, "parse_iso_or_str_to_ms", None) \
            or getattr(self.normalizer, "parse_expiry_to_ms", None)
        self.assertIsNotNone(
            self.read_from_normalizer,
            "normalizer.py não expõe leitor de data com nome conhecido",
        )

    def test_same_stamp_is_the_same_instant_in_both(self):
        for timestamp in STAMPS:
            with self.subTest(timestamp=timestamp):
                self.assertEqual(
                    self.read_from_normalizer(timestamp),
                    self.models.to_epoch_ms(timestamp),
                    f"normalizer e models discordam sobre {timestamp!r}. Um decide "
                    f"apagar a trava de rate limit, o outro decide desenhá-la na "
                    f"tela -- e com leitores diferentes eles brigam.",
                )

    def test_stamp_without_zone_is_read_as_utc(self):
        """O critério certo, explicitado: os gateways gravam em UTC.

        Assumir o fuso da máquina faria o mesmo dado significar horas diferentes
        em dois servidores, o que é indefensável para um painel que compara
        prazos.
        """
        without_zone = self.models.to_epoch_ms("2026-09-12T15:20:22")
        with_utc = self.models.to_epoch_ms("2026-09-12T15:20:22Z")
        self.assertEqual(
            without_zone, with_utc,
            "carimbo sem fuso tem de valer o mesmo que o carimbo em UTC",
        )


if __name__ == "__main__":
    unittest.main()
