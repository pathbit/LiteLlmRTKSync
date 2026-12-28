"""A stored expiry that cannot be read has a status of its own, and does not pass as "active"."""

import unittest

from litellm_rtksync.models import VirtualKeyRecord
from litellm_rtksync.render import render_keys_table


def key(**data):
    return VirtualKeyRecord.from_row({"key_alias": "fake", **data})


class UnreadableExpiry(unittest.TestCase):
    def test_a_virtual_key_with_an_unreadable_expiry_has_its_own_state(self):
        self.assertEqual(key(expires="31/12").health_status(900), "unknown_expiry")
        self.assertEqual(key().health_status(900), "active")

    def test_the_screen_says_so(self):
        self.assertIn("Unreadable expiry", render_keys_table([key(expires="31/12")], 900, "en"))


if __name__ == "__main__":
    unittest.main()
