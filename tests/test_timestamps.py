"""Formatting a timestamp twice has to give the same result.

`format_timestamp` replaced EVERY "T" of the string with a space. Applied once,
it got it right: `2026-09-13T19:08:48Z` became `2026-09-13 19:08:48 UTC`. Applied
to its own result — which is what happens when an already formatted value goes
through it again, and that is easy to happen without anyone noticing — it ate the
"T" of "UTC" and the screen showed `19:08:48 U C`.

That is how it showed up on the dashboard, and the defect looked like CSS: you
could swear the column was narrow and the word was breaking.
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
        """Only the separator at position 10 is replaced, not every T of the string."""
        self.assertIn("UTC", format_timestamp("2026-09-13T19:08:48Z"))

    def test_empty_value_does_not_crash(self):
        for entry in (None, "", "—"):
            self.assertIsInstance(format_timestamp(entry), str)

    def test_value_without_z_stays_readable(self):
        self.assertEqual(format_timestamp("2026-09-13T19:08:48"), "2026-09-13 19:08:48")


if __name__ == "__main__":
    unittest.main()
