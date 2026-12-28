"""Uma validade gravada que não dá para ler tem estado próprio, e não passa por "ativa"."""

import unittest

from litellm_rtksync.models import VirtualKeyRecord
from litellm_rtksync.render import render_keys_table


def chave(**dados):
    return VirtualKeyRecord.from_row({"key_alias": "fake", **dados})


class ValidadeIlegivel(unittest.TestCase):
    def test_a_virtual_key_with_an_unreadable_expiry_has_its_own_state(self):
        self.assertEqual(chave(expires="31/12").health_status(900), "unknown_expiry")
        self.assertEqual(chave().health_status(900), "active")

    def test_the_screen_says_so(self):
        self.assertIn("Unreadable expiry", render_keys_table([chave(expires="31/12")], 900, "en"))


if __name__ == "__main__":
    unittest.main()
