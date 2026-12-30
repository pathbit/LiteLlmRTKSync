"""LiteLLM key expiry, dashboard timestamps and rate limits use the same UTC clock."""

import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from litellm_rtksync import models


DEADLINE = datetime(2026, 9, 12, 15, 20, 22, tzinfo=timezone.utc)
EPOCH_MS = int(DEADLINE.timestamp() * 1000)


class GatewayDeadlines(unittest.TestCase):
    def test_key_and_connection_show_the_same_expiry(self):
        for value, expected in (
            ("2026-09-12T15:20:22", EPOCH_MS),
            ("2026-09-12T15:20:22Z", EPOCH_MS),
            ("2026-09-12T15:20:22.336Z", EPOCH_MS + 336),
            ("2026-09-12T15:20:22+00:00", EPOCH_MS),
            ("2026-09-12T12:20:22-03:00", EPOCH_MS),
            (str(EPOCH_MS), EPOCH_MS),
            (EPOCH_MS, EPOCH_MS),
            (EPOCH_MS // 1000, EPOCH_MS),
            ("", None),
            (None, None),
        ):
            with self.subTest(value=value):
                key = models.VirtualKeyRecord.from_row({"expires": value})
                connection = models.ConnectionRecord.from_row({"expiresAt": value})
                self.assertEqual(key.expires_at_ms, expected)
                self.assertEqual(connection.expires_at_ms, expected)
                iso = datetime.fromtimestamp(expected / 1000, timezone.utc).isoformat() if expected else None
                self.assertEqual(key.to_dict()["expiresAt"], iso)

    def test_stamp_without_zone_is_read_as_utc(self):
        stamp = "2026-09-12T15:20:22"
        self.assertEqual(models.parse_instant(stamp), DEADLINE)
        key = models.VirtualKeyRecord.from_row({"expires": stamp})
        connection = models.ConnectionRecord.from_row({"rateLimitedUntil": stamp})
        with patch.object(models, "time") as clock:
            clock.time.return_value = DEADLINE.timestamp() - 1
            self.assertTrue(connection.rate_limit_active)
            self.assertEqual(key.health_status(), "expiring_soon")
            clock.time.return_value = DEADLINE.timestamp()
            self.assertFalse(connection.rate_limit_active)
            self.assertEqual(key.health_status(), "expired")


if __name__ == "__main__":
    unittest.main()
