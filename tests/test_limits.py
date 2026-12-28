"""Coherence of the limit hierarchy.

LiteLLM accepts, without complaining, a key whose `rpm_limit` is ten times that
of the team that contains it — checked against a real proxy, not deduced from the
code. The limit that applies in practice is always the most restrictive one on
the path, so the larger number exists only in the registration. Whoever
configured it thinks they have 600 and gets 60.
"""

import unittest

from litellm_rtksync.config import Settings
from litellm_rtksync.gateway import (
    CAP_FIELDS,
    SEVERITY_INCOHERENT,
    SEVERITY_UNCAPPED,
    SyncEngine,
    evaluate,
)
from litellm_rtksync.logs import get_logger


def key(alias, team_id=None, **caps):
    return {"key_alias": alias, "team_id": team_id, **caps}


def time(team_id, alias, **caps):
    return {"team_id": team_id, "team_alias": alias, **caps}


class TestKeyAgainstTeam(unittest.TestCase):
    def setUp(self):
        self.times = [time("t1", "time-restrito", rpm_limit=60, tpm_limit=10_000, max_budget=10)]

    def test_a_key_within_the_team_cap_raises_nothing(self):
        rel = evaluate([key("ok", "t1", rpm_limit=30)], self.times)
        self.assertTrue(rel.coherent)
        self.assertEqual(rel.by_severity(SEVERITY_INCOHERENT), [])

    def test_a_key_above_the_team_cap_is_flagged(self):
        rel = evaluate([key("demais", "t1", rpm_limit=600)], self.times)
        self.assertFalse(rel.coherent)
        finding_count = rel.by_severity(SEVERITY_INCOHERENT)
        self.assertEqual(len(finding_count), 1)
        self.assertEqual(finding_count[0].field_name, "rpm_limit")
        self.assertEqual(finding_count[0].key_value, 600)
        self.assertEqual(finding_count[0].cap_value, 60)

    def test_a_key_equal_to_the_cap_is_coherent(self):
        """Equal is not greater: the limit applies exactly as written."""
        rel = evaluate([key("no-limite", "t1", rpm_limit=60)], self.times)
        self.assertTrue(rel.coherent)

    def test_every_capped_field_is_checked_not_just_rpm(self):
        excessive = key("tudo-demais", "t1", rpm_limit=61, tpm_limit=10_001, max_budget=11)
        rel = evaluate([excessive], self.times)
        fields = {a.field_name for a in rel.by_severity(SEVERITY_INCOHERENT)}
        self.assertEqual(fields, {"rpm_limit", "tpm_limit", "max_budget"})

    def test_a_key_without_a_limit_inherits_and_is_not_flagged(self):
        rel = evaluate([key("sem-limite", "t1")], self.times)
        self.assertTrue(rel.coherent)
        self.assertEqual(rel.finding_count, [])

    def test_the_message_says_what_actually_happens(self):
        rel = evaluate([key("demais", "t1", rpm_limit=600)], self.times)
        message = rel.by_severity(SEVERITY_INCOHERENT)[0].message
        self.assertIn("600", message)
        self.assertIn("60", message)
        self.assertIn("time-restrito", message)
        # The point of the message is to state the consequence, not only the number.
        self.assertIn("vale o teto", message)


class TestKeyWithoutTeam(unittest.TestCase):
    def test_a_teamless_key_is_measured_against_the_platform_default(self):
        rel = evaluate([key("avulsa", None, rpm_limit=5000)], [], {"rpm_limit": 1000})
        finding_count = rel.by_severity(SEVERITY_INCOHERENT)
        self.assertEqual(len(finding_count), 1)
        self.assertEqual(finding_count[0].cap_level, "padrão da plataforma")

    def test_with_no_cap_anywhere_the_case_is_reported_but_is_not_an_error(self):
        rel = evaluate([key("avulsa", None, rpm_limit=5000)], [], {})
        self.assertTrue(rel.coherent, "sem teto e uma escolha, nao um erro")
        self.assertEqual(len(rel.by_severity(SEVERITY_UNCAPPED)), 1)


class TestTeamAgainstPlatform(unittest.TestCase):
    def test_a_team_above_the_platform_default_is_flagged(self):
        rel = evaluate([], [time("t1", "time-folgado", rpm_limit=5000)], {"rpm_limit": 1000})
        finding_count = rel.by_severity(SEVERITY_INCOHERENT)
        self.assertEqual(len(finding_count), 1)
        self.assertEqual(finding_count[0].key_alias, "time-folgado")

    def test_a_team_within_the_platform_default_raises_nothing(self):
        rel = evaluate([], [time("t1", "time-ok", rpm_limit=500)], {"rpm_limit": 1000})
        self.assertTrue(rel.coherent)


class TestDegenerateValues(unittest.TestCase):
    """Zero, empty and text show up in real registrations and cannot become an accusation."""

    def test_zero_on_a_team_is_a_cap_of_zero_not_the_absence_of_a_cap(self):
        # This test used to pin the opposite ("zero means no limit"). Measured on gateway
        # 1.115.0: a limit of zero refuses every request.
        rel = evaluate([key("k", "t1", rpm_limit=10)], [time("t1", "t", rpm_limit=0)])
        self.assertFalse(rel.coherent)
        self.assertEqual(rel.by_severity(SEVERITY_UNCAPPED), [])
        messages = [a.message for a in rel.by_severity(SEVERITY_INCOHERENT)]
        self.assertEqual(len(messages), 2, messages)
        self.assertTrue(any("a chave 'k' declara 10, acima do teto de 0" in m for m in messages))
        self.assertTrue(any("o time 't' declara 0" in m for m in messages))

    def test_an_empty_string_is_not_a_limit(self):
        rel = evaluate([key("k", "t1", rpm_limit="")], [time("t1", "t", rpm_limit=60)])
        self.assertEqual(rel.finding_count, [])

    def test_unparseable_text_never_raises(self):
        rel = evaluate([key("k", "t1", rpm_limit="ilimitado")], [time("t1", "t", rpm_limit=60)])
        self.assertEqual(rel.finding_count, [])

    def test_a_number_too_large_for_a_float_and_nan_never_raise_and_are_not_limits(self):
        # A 400-digit integer is valid JSON; float() of it raises OverflowError, which
        # took down the whole cycle. And "nan" came out as a finding: "declares nan".
        for value in (10 ** 400, "nan", float("nan")):
            for field_name in CAP_FIELDS:
                with self.subTest(value=str(value)[:12], field_name=field_name):
                    rel = evaluate([key("k", "t1", **{field_name: value})], [time("t1", "t", **{field_name: 60})])
                    self.assertEqual(rel.finding_count, [])

    def test_nan_is_not_a_limit_where_nothing_above_caps_it_either(self):
        # With a cap above, `nan > cap` is false and nothing comes out anyway: it is
        # without a cap that NaN became the finding "declares nan and nothing above it limits".
        for value in ("nan", float("nan")):
            for field_name in CAP_FIELDS:
                with self.subTest(value=repr(value), field_name=field_name):
                    self.assertEqual(evaluate([key("k", **{field_name: value})], []).finding_count, [])
                    rel = evaluate([key("k", "t1", **{field_name: value})], [time("t1", "t")])
                    self.assertEqual(rel.finding_count, [])

    def test_a_key_pointing_at_an_unknown_team_falls_back_to_the_platform(self):
        rel = evaluate([key("k", "time-que-nao-existe", rpm_limit=5000)], [], {"rpm_limit": 100})
        self.assertEqual(len(rel.by_severity(SEVERITY_INCOHERENT)), 1)

    def test_the_field_list_is_the_one_the_schema_actually_has(self):
        self.assertEqual(
            set(CAP_FIELDS),
            {"tpm_limit", "rpm_limit", "max_parallel_requests", "max_budget"},
        )


class TestZeroLimit(unittest.TestCase):
    """A declared zero closes the key: HTTP 422 (budget) and 429 (rpm) on the real gateway."""

    def findings_of(self, **caps):
        rel = evaluate([key("fechada", None, **caps)], [])
        return rel, rel.by_severity(SEVERITY_INCOHERENT)

    def test_a_zero_in_any_capped_field_blocks_the_key(self):
        for field_name in ("max_budget", "rpm_limit", "tpm_limit", "max_parallel_requests"):
            with self.subTest(field_name=field_name):
                rel, finding_count = self.findings_of(**{field_name: 0})
                self.assertFalse(rel.coherent)
                self.assertEqual(len(rel.finding_count), 1)
                self.assertEqual(len(finding_count), 1)
                self.assertEqual(finding_count[0].field_name, field_name)
                self.assertEqual(finding_count[0].key_value, 0)
                self.assertEqual(finding_count[0].cap_level, "key")
                self.assertIn(f"{field_name}: a chave 'fechada' declara 0", finding_count[0].message)
                self.assertIn("o gateway recusa toda requisição desta chave", finding_count[0].message)

    def test_zero_as_text_or_decimal_is_still_zero(self):
        for value in ("0", 0.0, "0.0"):
            with self.subTest(value=value):
                _, finding_count = self.findings_of(rpm_limit=value)
                self.assertEqual(len(finding_count), 1)

    def test_an_absent_limit_stays_not_declared(self):
        for value in (None, ""):
            with self.subTest(value=value):
                rel, finding_count = self.findings_of(rpm_limit=value, max_budget=value)
                self.assertTrue(rel.coherent)
                self.assertEqual(rel.finding_count, [])

    def test_a_positive_limit_is_not_a_block(self):
        rel = evaluate([key("aberta", "t1", rpm_limit=30, max_budget=5)],
                      [time("t1", "t", rpm_limit=60, max_budget=10)])
        self.assertTrue(rel.coherent)
        self.assertEqual(rel.finding_count, [])

    def test_a_negative_or_boolean_value_never_becomes_an_accusation(self):
        rel, _ = self.findings_of(rpm_limit=-1, tpm_limit=False, max_budget=True)
        self.assertEqual(rel.finding_count, [])

    def test_a_zero_on_the_team_blocks_every_key_of_the_team(self):
        for field_name in ("max_budget", "rpm_limit", "tpm_limit", "max_parallel_requests"):
            with self.subTest(field_name=field_name):
                rel = evaluate([key("sem-limite-proprio", "t1")], [time("t1", "fechado", **{field_name: 0})])
                finding_count = rel.by_severity(SEVERITY_INCOHERENT)
                self.assertEqual(len(finding_count), 1)
                self.assertEqual(finding_count[0].cap_level, "team")
                self.assertIn(f"{field_name}: o time 'fechado' declara 0", finding_count[0].message)
                self.assertIn("recusa toda requisição das chaves deste time", finding_count[0].message)

    def test_a_zero_in_the_platform_setting_is_still_no_cap_declared(self):
        """`PLATFORM_*` is configuration from here, not a gateway field."""
        rel = evaluate([key("avulsa", None, rpm_limit=5000)], [time("t1", "t", rpm_limit=100)],
                      {"rpm_limit": 0, "tpm_limit": 0, "max_budget": 0.0})
        self.assertTrue(rel.coherent)
        self.assertEqual(len(rel.by_severity(SEVERITY_UNCAPPED)), 1)

    def test_the_finding_serializes_with_the_zero_and_the_level(self):
        _, finding_count = self.findings_of(max_budget=0)
        data = finding_count[0].to_dict()
        self.assertEqual((data["keyValue"], data["capValue"], data["capLevel"]), (0, 0, "key"))
        self.assertEqual(data["severity"], SEVERITY_INCOHERENT)
        self.assertIn("recusa toda requisição", data["message"])

    def test_the_cycle_counts_and_logs_the_zero_limit(self):
        class FakeClient:
            def list_keys(self):
                return [key("orcamento-zero", None, max_budget=0),
                        key("rpm-zero", None, rpm_limit=0),
                        key("normal", None, rpm_limit=5)]

            def list_teams(self):
                return []

            def list_models(self):
                return []

        engine = SyncEngine(Settings(validate_credentials=False), client=FakeClient())
        with self.assertLogs(get_logger(), level="WARNING") as record:
            digest = engine.sync_all()
        self.assertEqual(digest["limit_findings"], 2)
        caps = [d for d in digest["details"] if d["kind"] == "limit"]
        self.assertEqual({d["name"] for d in caps}, {"orcamento-zero", "rpm-zero"})
        self.assertTrue(all("recusa toda requisição desta chave" in d["actions"][0] for d in caps))
        self.assertEqual(sum("recusa toda requisição" in line for line in record.output), 2)

    def test_a_zero_limit_is_not_logged_as_a_key_blocked_in_the_proxy(self):
        """`blocked` in the registration and a zero limit give the same state, but not the same sentence."""
        class FakeClient:
            def list_keys(self):
                return [key("rpm-zero", None, rpm_limit=0),
                        dict(key("bloqueada-de-fato", None), blocked=True)]

            def list_teams(self):
                return []

            def list_models(self):
                return []

        engine = SyncEngine(Settings(validate_credentials=False), client=FakeClient())
        with self.assertLogs(get_logger(), level="WARNING") as record:
            digest = engine.sync_all()
        notes = {d["name"]: d["actions"] for d in digest["details"] if d["kind"] == "key"}
        self.assertEqual(notes["bloqueada-de-fato"], ["bloqueada no proxy"])
        self.assertEqual(len(notes["rpm-zero"]), 1)
        self.assertIn("limite zero", notes["rpm-zero"][0])
        self.assertNotEqual(notes["rpm-zero"], ["bloqueada no proxy"])
        line = next(l for l in record.output if "[key · rpm-zero]" in l)
        self.assertIn("limite zero declarado", line)
        # Both are counted as blocked, and neither as expiring.
        self.assertEqual(digest["summary"]["blocked"], 2)
        self.assertEqual(digest["expiring"], 0)


class TestReport(unittest.TestCase):
    def test_the_count_covers_every_key_even_the_healthy_ones(self):
        rel = evaluate(
            [key("a", "t1", rpm_limit=10), key("b", "t1", rpm_limit=600)],
            [time("t1", "t", rpm_limit=60)],
        )
        self.assertEqual(rel.keys_checked, 2)
        self.assertEqual(len(rel.by_severity(SEVERITY_INCOHERENT)), 1)

    def test_the_finding_serializes_without_leaking_a_token(self):
        rel = evaluate([{"token": "sk-SEGREDO-INTEIRO", "team_id": "t1", "rpm_limit": 600}],
                      [time("t1", "t", rpm_limit=60)])
        raw = str(rel.by_severity(SEVERITY_INCOHERENT)[0].to_dict())
        self.assertNotIn("sk-SEGREDO-INTEIRO", raw)


if __name__ == "__main__":
    unittest.main()
