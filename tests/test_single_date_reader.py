"""The product reads dates in one way only.

There were two readers for the same field. `models.to_epoch_ms` read an ISO
timestamp without a time zone as UTC -- which is how the gateways write it -- and
`normalizer.parse_iso_or_str_to_ms` let Python assume the machine's time zone. On
this machine (-03) that gave a three-hour difference for the same text.

It was not an academic difference: the normalizer is what decides to ERASE the
rate-limit lock when it has expired, and models is what decides to SHOW
`rate_limited` on the screen. With readers that disagree, the dashboard could
draw a lock that the synchronizer itself had already considered expired -- or
worse, the synchronizer could erase a lock that still applied.

No test covered this, and it was a skeptic reading the diff who noticed. This
test exists so that the two do not diverge again: any timestamp has to mean the
same instant to both modules.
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
    raise AssertionError("this repository has no src/<package>/identity.py")


PACKAGE_DIR = package_name()

# The formats the gateways really write, including the crooked ones that gave
# rise to this family of projects.
STAMPS = (
    "2026-09-12T15:20:22",            # ISO without time zone -- the case that diverged
    "2026-09-12T15:20:22Z",           # ISO in explicit UTC
    "2026-09-12T15:20:22.336Z",       # with milliseconds
    "2026-09-12T15:20:22+00:00",      # explicit offset
    "1789226422000",                  # epoch in ms, stored as TEXT
    1789226422000,                    # epoch in ms, numeric
    1789226422,                       # epoch in seconds
    "",                               # empty
    None,                             # absent
)


class BothModulesReadTheSameDate(unittest.TestCase):
    def setUp(self):
        from importlib import import_module
        self.models = import_module(f"{PACKAGE_DIR}.models")
        try:
            self.normalizer = import_module(f"{PACKAGE_DIR}.normalizer")
        except ModuleNotFoundError:
            self.skipTest("this product has no normalizer.py")
        # The function name differs between the siblings; what matters is the criterion.
        self.read_from_normalizer = getattr(self.normalizer, "parse_iso_or_str_to_ms", None) \
            or getattr(self.normalizer, "parse_expiry_to_ms", None)
        self.assertIsNotNone(
            self.read_from_normalizer,
            "normalizer.py exposes no date reader with a known name",
        )

    def test_same_stamp_is_the_same_instant_in_both(self):
        for timestamp in STAMPS:
            with self.subTest(timestamp=timestamp):
                self.assertEqual(
                    self.read_from_normalizer(timestamp),
                    self.models.to_epoch_ms(timestamp),
                    f"normalizer and models disagree about {timestamp!r}. One decides "
                    f"to erase the rate-limit lock, the other decides to draw it on the "
                    f"screen -- and with different readers they fight.",
                )

    def test_stamp_without_zone_is_read_as_utc(self):
        """The right criterion, spelled out: the gateways write in UTC.

        Assuming the machine's time zone would make the same data mean different hours on
        two servers, which is indefensible for a dashboard that compares deadlines.
        """
        without_zone = self.models.to_epoch_ms("2026-09-12T15:20:22")
        with_utc = self.models.to_epoch_ms("2026-09-12T15:20:22Z")
        self.assertEqual(
            without_zone, with_utc,
            "a timestamp without a time zone has to equal the timestamp in UTC",
        )


if __name__ == "__main__":
    unittest.main()
