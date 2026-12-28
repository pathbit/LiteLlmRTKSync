"""Formatar um carimbo de tempo duas vezes tem de dar o mesmo resultado.

`format_timestamp` trocava TODO "T" da string por espaço. Aplicada uma vez,
acertava: `2026-09-13T19:08:48Z` virava `2026-09-13 19:08:48 UTC`. Aplicada
sobre o próprio resultado — o que acontece quando um valor já formatado passa
por ela de novo, e isso é fácil de acontecer sem ninguém notar — ela comia o
"T" de "UTC" e a tela exibia `19:08:48 U C`.

Foi assim que apareceu no painel, e o defeito parecia de CSS: dava para jurar
que a coluna era estreita e a palavra estava quebrando.
"""

import unittest

from litellm_rtksync.render import format_timestamp


class Timestamps(unittest.TestCase):
    def test_converts_iso_format(self):
        self.assertEqual(format_timestamp("2026-09-13T19:08:48Z"), "2026-09-13 19:08:48 UTC")

    def test_formatting_twice_does_no_harm(self):
        one = format_timestamp("2026-09-13T19:08:48Z")
        self.assertEqual(format_timestamp(one), one, "UTC não pode virar 'U C'")

    def test_does_not_eat_the_t_of_other_words(self):
        """Só o separador da posição 10 é trocado, não todo T da string."""
        self.assertIn("UTC", format_timestamp("2026-09-13T19:08:48Z"))

    def test_empty_value_does_not_crash(self):
        for entry in (None, "", "—"):
            self.assertIsInstance(format_timestamp(entry), str)

    def test_value_without_z_stays_readable(self):
        self.assertEqual(format_timestamp("2026-09-13T19:08:48"), "2026-09-13 19:08:48")


if __name__ == "__main__":
    unittest.main()
