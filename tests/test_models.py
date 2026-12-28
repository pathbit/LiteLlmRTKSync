"""Status of a virtual key and of a registered model.

Two rules inherited from the sibling projects, which apply here just the same:

- an undeclared expiry is **not** "unlimited" — saying "unlimited" claims
  something the data does not support, and it was exactly the complaint that
  motivated the rule;
- no projection returns a secret: the virtual key appears by alias or masked,
  and from the model only whether it *has* a key comes out, never which one.
"""

import unittest
from datetime import datetime, timedelta, timezone

from litellm_rtksync.models import (
    HEALTH_ACTIVE,
    HEALTH_BLOCKED,
    HEALTH_EXPIRED,
    HEALTH_EXPIRING_SOON,
    HEALTH_OVER_BUDGET,
    RegisteredModelRecord,
    VirtualKeyRecord,
    parse_instant,
    summarize,
)

NOW = datetime.now(timezone.utc)


def from_now(**delta):
    return (NOW + timedelta(**delta)).isoformat().replace("+00:00", "Z")


class TestInstantParsing(unittest.TestCase):
    def test_iso_with_a_zulu_suffix(self):
        self.assertEqual(parse_instant("2026-09-12T15:20:22.362Z").year, 2026)

    def test_a_numeric_epoch_written_as_text(self):
        """The shape that gave rise to this whole family of projects."""
        instant = parse_instant("1789226422362")
        self.assertIsNotNone(instant, "epoch em texto nao pode virar None")
        self.assertEqual(instant.year, 2026)

    def test_seconds_and_milliseconds_land_on_the_same_moment(self):
        self.assertEqual(parse_instant(1789226422), parse_instant(1789226422000))

    def test_a_naive_timestamp_is_assumed_utc(self):
        self.assertEqual(parse_instant("2026-09-12T15:20:22").tzinfo, timezone.utc)

    def test_nonsense_is_none_and_never_raises(self):
        for value in (None, "", "amanhã", [], {}):
            self.assertIsNone(parse_instant(value))


class TestKeyHealth(unittest.TestCase):
    def test_a_key_well_inside_its_validity_is_active(self):
        key = VirtualKeyRecord({"key_alias": "k", "expires": from_now(days=30)})
        self.assertEqual(key.health_status(), HEALTH_ACTIVE)

    def test_a_key_inside_the_margin_is_expiring(self):
        key = VirtualKeyRecord({"key_alias": "k", "expires": from_now(minutes=5)})
        self.assertEqual(key.health_status(margin_seconds=900), HEALTH_EXPIRING_SOON)

    def test_a_key_past_its_validity_is_expired(self):
        key = VirtualKeyRecord({"key_alias": "k", "expires": from_now(days=-1)})
        self.assertEqual(key.health_status(), HEALTH_EXPIRED)

    def test_a_blocked_key_is_blocked_before_anything_else(self):
        key = VirtualKeyRecord({"key_alias": "k", "blocked": True, "expires": from_now(days=30)})
        self.assertEqual(key.health_status(), HEALTH_BLOCKED)

    def test_a_key_at_its_budget_is_over_budget(self):
        key = VirtualKeyRecord({"key_alias": "k", "spend": 10.0, "max_budget": 10.0})
        self.assertEqual(key.health_status(), HEALTH_OVER_BUDGET)

    def test_an_expired_key_that_also_burned_its_budget_reads_as_expired(self):
        key = VirtualKeyRecord({"key_alias": "k", "spend": 99, "max_budget": 10,
                            "expires": from_now(days=-1)})
        self.assertEqual(key.health_status(), HEALTH_EXPIRED)

    def test_a_key_with_no_declared_expiry_is_active_and_never_unlimited(self):
        key = VirtualKeyRecord({"key_alias": "k"})
        self.assertEqual(key.health_status(), HEALTH_ACTIVE)
        self.assertIsNone(key.remaining_seconds)
        projection = str(key.to_dict()).lower()
        self.assertNotIn("unlimited", projection)
        self.assertNotIn("ilimitad", projection)

    def test_a_zero_budget_is_a_budget_of_zero_and_the_key_is_over_it(self):
        # This test used to pin the opposite. Measured on gateway 1.115.0: with
        # max_budget 0 every request gets HTTP 422 "Budget has been exceeded".
        key = VirtualKeyRecord({"key_alias": "k", "spend": 0.0, "max_budget": 0})
        self.assertEqual(key.max_budget, 0)
        self.assertEqual(key.to_dict()["maxBudget"], 0)
        self.assertEqual(key.health_status(), HEALTH_OVER_BUDGET)

    def test_an_absent_budget_is_still_not_declared(self):
        key = VirtualKeyRecord({"key_alias": "k", "spend": 3.0, "max_budget": None})
        self.assertIsNone(key.max_budget)
        self.assertEqual(key.health_status(), HEALTH_ACTIVE)

    def test_an_instant_too_large_for_a_float_is_no_instant(self):
        for value in (10 ** 400, -(10 ** 400), float("inf"), float("nan"), "inf", "nan", "1e999", "9" * 400):
            with self.subTest(value=str(value)[:12]):
                self.assertIsNone(parse_instant(value))

    def test_a_number_too_large_for_a_float_never_raises(self):
        # float() of a 400-digit integer raises OverflowError.
        huge = 10 ** 400
        key = VirtualKeyRecord({
            "key_alias": "k", "spend": huge, "max_budget": huge,
            "rpm_limit": huge, "tpm_limit": huge, "max_parallel_requests": huge,
        })
        self.assertEqual(key.spend, 0.0)
        self.assertIsNone(key.max_budget)
        self.assertFalse(key.zero_limit)
        self.assertEqual(key.health_status(), HEALTH_ACTIVE)

    def test_a_zero_rate_limit_shows_the_key_as_blocked(self):
        for field_name in ("rpm_limit", "tpm_limit", "max_parallel_requests"):
            with self.subTest(field_name=field_name):
                key = VirtualKeyRecord({"key_alias": "k", field_name: 0})
                self.assertEqual(key.health_status(), HEALTH_BLOCKED)
        for value in (None, 5, False):
            with self.subTest(value=value):
                key = VirtualKeyRecord({"key_alias": "k", "rpm_limit": value})
                self.assertEqual(key.health_status(), HEALTH_ACTIVE)


class TestKeyIdentification(unittest.TestCase):
    def test_the_alias_wins_when_there_is_one(self):
        self.assertEqual(VirtualKeyRecord({"key_alias": "producao"}).alias, "producao")

    def test_without_an_alias_the_token_is_masked(self):
        key = VirtualKeyRecord({"token": "sk-SEGREDO-QUE-NAO-PODE-VAZAR-123456"})
        self.assertNotIn("SEGREDO", key.alias)
        self.assertTrue(key.alias.endswith("123456"))

    def test_the_projection_never_carries_the_token(self):
        key = VirtualKeyRecord({"token": "sk-SEGREDO-QUE-NAO-PODE-VAZAR-123456",
                            "expires": from_now(days=1)})
        self.assertNotIn("SEGREDO", str(key.to_dict()))


class TestRegisteredModel(unittest.TestCase):
    def test_the_provider_comes_from_the_model_prefix(self):
        m = RegisteredModelRecord({"model_name": "gpt-4o", "litellm_params": {"model": "openai/gpt-4o"}})
        self.assertEqual(m.provider, "openai")

    def test_a_key_held_in_the_environment_is_reported_as_such(self):
        m = RegisteredModelRecord({"model_name": "x", "litellm_params": {"api_key": "os.environ/OPENAI_API_KEY"}})
        self.assertTrue(m.key_is_env_reference)

    def test_the_projection_says_whether_there_is_a_key_never_which(self):
        m = RegisteredModelRecord({"model_name": "x", "litellm_params": {"api_key": "sk-SEGREDO-INTEIRO-AQUI"}})
        projected = m.to_dict()
        self.assertTrue(projected["hasApiKey"])
        self.assertNotIn("SEGREDO", str(projected))

    def test_a_named_credential_is_detected(self):
        m = RegisteredModelRecord({"model_name": "x", "litellm_params": {"litellm_credential_name": "azure-prod"}})
        self.assertTrue(m.uses_named_credential)

    def test_malformed_params_never_raise(self):
        m = RegisteredModelRecord({"model_name": "x", "litellm_params": "isto-nao-e-um-dicionario"})
        self.assertEqual(m.params, {})
        self.assertEqual(m.provider, "")
        self.assertFalse(m.to_dict()["hasApiKey"])


class TestSummary(unittest.TestCase):
    def test_the_summary_counts_each_state(self):
        keys = [
            VirtualKeyRecord({"key_alias": "a", "expires": from_now(days=30)}),
            VirtualKeyRecord({"key_alias": "b", "expires": from_now(minutes=5)}),
            VirtualKeyRecord({"key_alias": "c", "expires": from_now(days=-1)}),
            VirtualKeyRecord({"key_alias": "d", "blocked": True}),
        ]
        digest = summarize(keys, margin_seconds=900)
        self.assertEqual(digest[HEALTH_ACTIVE], 1)
        self.assertEqual(digest[HEALTH_EXPIRING_SOON], 1)
        self.assertEqual(digest[HEALTH_EXPIRED], 1)
        self.assertEqual(digest[HEALTH_BLOCKED], 1)


if __name__ == "__main__":
    unittest.main()
