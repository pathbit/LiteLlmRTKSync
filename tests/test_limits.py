"""Coerência da hierarquia de limites.

O LiteLLM aceita, sem reclamar, uma chave cujo `rpm_limit` é dez vezes o do time
que a contém — verificado contra um proxy real, não deduzido do código. O limite
que vale na prática é sempre o mais restritivo do caminho, então o número maior
existe só no cadastro. Quem configurou acha que tem 600 e recebe 60.
"""

import unittest

from litellm_rtksync.config import Settings
from litellm_rtksync.gateway import (
    CAMPOS_DE_TETO,
    SEVERIDADE_INCOERENTE,
    SEVERIDADE_SEM_TETO,
    SyncEngine,
    avaliar,
)
from litellm_rtksync.logs import get_logger


def chave(alias, team_id=None, **limites):
    return {"key_alias": alias, "team_id": team_id, **limites}


def time(team_id, alias, **limites):
    return {"team_id": team_id, "team_alias": alias, **limites}


class TestChaveContraTime(unittest.TestCase):
    def setUp(self):
        self.times = [time("t1", "time-restrito", rpm_limit=60, tpm_limit=10_000, max_budget=10)]

    def test_a_key_within_the_team_cap_raises_nothing(self):
        rel = avaliar([chave("ok", "t1", rpm_limit=30)], self.times)
        self.assertTrue(rel.coerente)
        self.assertEqual(rel.por_severidade(SEVERIDADE_INCOERENTE), [])

    def test_a_key_above_the_team_cap_is_flagged(self):
        rel = avaliar([chave("demais", "t1", rpm_limit=600)], self.times)
        self.assertFalse(rel.coerente)
        achados = rel.por_severidade(SEVERIDADE_INCOERENTE)
        self.assertEqual(len(achados), 1)
        self.assertEqual(achados[0].campo, "rpm_limit")
        self.assertEqual(achados[0].valor_da_chave, 600)
        self.assertEqual(achados[0].valor_do_teto, 60)

    def test_a_key_equal_to_the_cap_is_coherent(self):
        """Igual não é maior: o limite vale exatamente como está escrito."""
        rel = avaliar([chave("no-limite", "t1", rpm_limit=60)], self.times)
        self.assertTrue(rel.coerente)

    def test_every_capped_field_is_checked_not_just_rpm(self):
        excessiva = chave("tudo-demais", "t1", rpm_limit=61, tpm_limit=10_001, max_budget=11)
        rel = avaliar([excessiva], self.times)
        campos = {a.campo for a in rel.por_severidade(SEVERIDADE_INCOERENTE)}
        self.assertEqual(campos, {"rpm_limit", "tpm_limit", "max_budget"})

    def test_a_key_without_a_limit_inherits_and_is_not_flagged(self):
        rel = avaliar([chave("sem-limite", "t1")], self.times)
        self.assertTrue(rel.coerente)
        self.assertEqual(rel.achados, [])

    def test_the_message_says_what_actually_happens(self):
        rel = avaliar([chave("demais", "t1", rpm_limit=600)], self.times)
        mensagem = rel.por_severidade(SEVERIDADE_INCOERENTE)[0].mensagem
        self.assertIn("600", mensagem)
        self.assertIn("60", mensagem)
        self.assertIn("time-restrito", mensagem)
        # O ponto da mensagem e dizer a consequencia, nao so o numero.
        self.assertIn("vale o teto", mensagem)


class TestChaveSemTime(unittest.TestCase):
    def test_a_teamless_key_is_measured_against_the_platform_default(self):
        rel = avaliar([chave("avulsa", None, rpm_limit=5000)], [], {"rpm_limit": 1000})
        achados = rel.por_severidade(SEVERIDADE_INCOERENTE)
        self.assertEqual(len(achados), 1)
        self.assertEqual(achados[0].nivel_do_teto, "padrão da plataforma")

    def test_with_no_cap_anywhere_the_case_is_reported_but_is_not_an_error(self):
        rel = avaliar([chave("avulsa", None, rpm_limit=5000)], [], {})
        self.assertTrue(rel.coerente, "sem teto e uma escolha, nao um erro")
        self.assertEqual(len(rel.por_severidade(SEVERIDADE_SEM_TETO)), 1)


class TestTimeContraPlataforma(unittest.TestCase):
    def test_a_team_above_the_platform_default_is_flagged(self):
        rel = avaliar([], [time("t1", "time-folgado", rpm_limit=5000)], {"rpm_limit": 1000})
        achados = rel.por_severidade(SEVERIDADE_INCOERENTE)
        self.assertEqual(len(achados), 1)
        self.assertEqual(achados[0].key_alias, "time-folgado")

    def test_a_team_within_the_platform_default_raises_nothing(self):
        rel = avaliar([], [time("t1", "time-ok", rpm_limit=500)], {"rpm_limit": 1000})
        self.assertTrue(rel.coerente)


class TestValoresDegenerados(unittest.TestCase):
    """Zero, vazio e texto aparecem no cadastro real e não podem virar acusação."""

    def test_zero_on_a_team_is_a_cap_of_zero_not_the_absence_of_a_cap(self):
        # Antes este teste fixava o contrario ("zero e sem limite"). Medido no
        # gateway 1.115.0: limite zero recusa toda requisicao.
        rel = avaliar([chave("k", "t1", rpm_limit=10)], [time("t1", "t", rpm_limit=0)])
        self.assertFalse(rel.coerente)
        self.assertEqual(rel.por_severidade(SEVERIDADE_SEM_TETO), [])
        mensagens = [a.mensagem for a in rel.por_severidade(SEVERIDADE_INCOERENTE)]
        self.assertEqual(len(mensagens), 2, mensagens)
        self.assertTrue(any("a chave 'k' declara 10, acima do teto de 0" in m for m in mensagens))
        self.assertTrue(any("o time 't' declara 0" in m for m in mensagens))

    def test_an_empty_string_is_not_a_limit(self):
        rel = avaliar([chave("k", "t1", rpm_limit="")], [time("t1", "t", rpm_limit=60)])
        self.assertEqual(rel.achados, [])

    def test_unparseable_text_never_raises(self):
        rel = avaliar([chave("k", "t1", rpm_limit="ilimitado")], [time("t1", "t", rpm_limit=60)])
        self.assertEqual(rel.achados, [])

    def test_a_number_too_large_for_a_float_and_nan_never_raise_and_are_not_limits(self):
        # Um inteiro de 400 dígitos é JSON válido; float() dele levanta
        # OverflowError, que derrubava o ciclo inteiro. E "nan" saía como
        # achado: "declara nan".
        for valor in (10 ** 400, "nan", float("nan")):
            for campo in CAMPOS_DE_TETO:
                with self.subTest(valor=str(valor)[:12], campo=campo):
                    rel = avaliar([chave("k", "t1", **{campo: valor})], [time("t1", "t", **{campo: 60})])
                    self.assertEqual(rel.achados, [])

    def test_nan_is_not_a_limit_where_nothing_above_caps_it_either(self):
        # Com teto acima, `nan > teto` é falso e nada sai de qualquer jeito: é
        # sem teto que o NaN virava o achado "declara nan e nada acima dela limita".
        for valor in ("nan", float("nan")):
            for campo in CAMPOS_DE_TETO:
                with self.subTest(valor=repr(valor), campo=campo):
                    self.assertEqual(avaliar([chave("k", **{campo: valor})], []).achados, [])
                    rel = avaliar([chave("k", "t1", **{campo: valor})], [time("t1", "t")])
                    self.assertEqual(rel.achados, [])

    def test_a_key_pointing_at_an_unknown_team_falls_back_to_the_platform(self):
        rel = avaliar([chave("k", "time-que-nao-existe", rpm_limit=5000)], [], {"rpm_limit": 100})
        self.assertEqual(len(rel.por_severidade(SEVERIDADE_INCOERENTE)), 1)

    def test_the_field_list_is_the_one_the_schema_actually_has(self):
        self.assertEqual(
            set(CAMPOS_DE_TETO),
            {"tpm_limit", "rpm_limit", "max_parallel_requests", "max_budget"},
        )


class TestLimiteZero(unittest.TestCase):
    """Zero declarado fecha a chave: HTTP 422 (orçamento) e 429 (rpm) no gateway real."""

    def achados_de(self, **limites):
        rel = avaliar([chave("fechada", None, **limites)], [])
        return rel, rel.por_severidade(SEVERIDADE_INCOERENTE)

    def test_a_zero_in_any_capped_field_blocks_the_key(self):
        for campo in ("max_budget", "rpm_limit", "tpm_limit", "max_parallel_requests"):
            with self.subTest(campo=campo):
                rel, achados = self.achados_de(**{campo: 0})
                self.assertFalse(rel.coerente)
                self.assertEqual(len(rel.achados), 1)
                self.assertEqual(len(achados), 1)
                self.assertEqual(achados[0].campo, campo)
                self.assertEqual(achados[0].valor_da_chave, 0)
                self.assertEqual(achados[0].nivel_do_teto, "chave")
                self.assertIn(f"{campo}: a chave 'fechada' declara 0", achados[0].mensagem)
                self.assertIn("o gateway recusa toda requisição desta chave", achados[0].mensagem)

    def test_zero_as_text_or_decimal_is_still_zero(self):
        for valor in ("0", 0.0, "0.0"):
            with self.subTest(valor=valor):
                _, achados = self.achados_de(rpm_limit=valor)
                self.assertEqual(len(achados), 1)

    def test_an_absent_limit_stays_not_declared(self):
        for valor in (None, ""):
            with self.subTest(valor=valor):
                rel, achados = self.achados_de(rpm_limit=valor, max_budget=valor)
                self.assertTrue(rel.coerente)
                self.assertEqual(rel.achados, [])

    def test_a_positive_limit_is_not_a_block(self):
        rel = avaliar([chave("aberta", "t1", rpm_limit=30, max_budget=5)],
                      [time("t1", "t", rpm_limit=60, max_budget=10)])
        self.assertTrue(rel.coerente)
        self.assertEqual(rel.achados, [])

    def test_a_negative_or_boolean_value_never_becomes_an_accusation(self):
        rel, _ = self.achados_de(rpm_limit=-1, tpm_limit=False, max_budget=True)
        self.assertEqual(rel.achados, [])

    def test_a_zero_on_the_team_blocks_every_key_of_the_team(self):
        for campo in ("max_budget", "rpm_limit", "tpm_limit", "max_parallel_requests"):
            with self.subTest(campo=campo):
                rel = avaliar([chave("sem-limite-proprio", "t1")], [time("t1", "fechado", **{campo: 0})])
                achados = rel.por_severidade(SEVERIDADE_INCOERENTE)
                self.assertEqual(len(achados), 1)
                self.assertEqual(achados[0].nivel_do_teto, "time")
                self.assertIn(f"{campo}: o time 'fechado' declara 0", achados[0].mensagem)
                self.assertIn("recusa toda requisição das chaves deste time", achados[0].mensagem)

    def test_a_zero_in_the_platform_setting_is_still_no_cap_declared(self):
        """`PLATFORM_*` é configuração daqui, não campo do gateway."""
        rel = avaliar([chave("avulsa", None, rpm_limit=5000)], [time("t1", "t", rpm_limit=100)],
                      {"rpm_limit": 0, "tpm_limit": 0, "max_budget": 0.0})
        self.assertTrue(rel.coerente)
        self.assertEqual(len(rel.por_severidade(SEVERIDADE_SEM_TETO)), 1)

    def test_the_finding_serializes_with_the_zero_and_the_level(self):
        _, achados = self.achados_de(max_budget=0)
        dados = achados[0].to_dict()
        self.assertEqual((dados["keyValue"], dados["capValue"], dados["capLevel"]), (0, 0, "chave"))
        self.assertEqual(dados["severity"], SEVERIDADE_INCOERENTE)
        self.assertIn("recusa toda requisição", dados["message"])

    def test_the_cycle_counts_and_logs_the_zero_limit(self):
        class ClienteFalso:
            def list_keys(self):
                return [chave("orcamento-zero", None, max_budget=0),
                        chave("rpm-zero", None, rpm_limit=0),
                        chave("normal", None, rpm_limit=5)]

            def list_teams(self):
                return []

            def list_models(self):
                return []

        motor = SyncEngine(Settings(validate_credentials=False), client=ClienteFalso())
        with self.assertLogs(get_logger(), level="WARNING") as registro:
            resumo = motor.sync_all()
        self.assertEqual(resumo["limit_findings"], 2)
        limites = [d for d in resumo["details"] if d["kind"] == "limit"]
        self.assertEqual({d["name"] for d in limites}, {"orcamento-zero", "rpm-zero"})
        self.assertTrue(all("recusa toda requisição desta chave" in d["actions"][0] for d in limites))
        self.assertEqual(sum("recusa toda requisição" in linha for linha in registro.output), 2)

    def test_a_zero_limit_is_not_logged_as_a_key_blocked_in_the_proxy(self):
        """`blocked` no cadastro e limite zero dão o mesmo estado, mas não a mesma frase."""
        class ClienteFalso:
            def list_keys(self):
                return [chave("rpm-zero", None, rpm_limit=0),
                        dict(chave("bloqueada-de-fato", None), blocked=True)]

            def list_teams(self):
                return []

            def list_models(self):
                return []

        motor = SyncEngine(Settings(validate_credentials=False), client=ClienteFalso())
        with self.assertLogs(get_logger(), level="WARNING") as registro:
            resumo = motor.sync_all()
        notas = {d["name"]: d["actions"] for d in resumo["details"] if d["kind"] == "key"}
        self.assertEqual(notas["bloqueada-de-fato"], ["bloqueada no proxy"])
        self.assertEqual(len(notas["rpm-zero"]), 1)
        self.assertIn("limite zero", notas["rpm-zero"][0])
        self.assertNotEqual(notas["rpm-zero"], ["bloqueada no proxy"])
        linha = next(l for l in registro.output if "[chave · rpm-zero]" in l)
        self.assertIn("limite zero declarado", linha)
        # Both are counted as blocked, and neither as expiring.
        self.assertEqual(resumo["summary"]["blocked"], 2)
        self.assertEqual(resumo["expiring"], 0)


class TestRelatorio(unittest.TestCase):
    def test_the_count_covers_every_key_even_the_healthy_ones(self):
        rel = avaliar(
            [chave("a", "t1", rpm_limit=10), chave("b", "t1", rpm_limit=600)],
            [time("t1", "t", rpm_limit=60)],
        )
        self.assertEqual(rel.chaves_avaliadas, 2)
        self.assertEqual(len(rel.por_severidade(SEVERIDADE_INCOERENTE)), 1)

    def test_the_finding_serializes_without_leaking_a_token(self):
        rel = avaliar([{"token": "sk-SEGREDO-INTEIRO", "team_id": "t1", "rpm_limit": 600}],
                      [time("t1", "t", rpm_limit=60)])
        bruto = str(rel.por_severidade(SEVERIDADE_INCOERENTE)[0].to_dict())
        self.assertNotIn("sk-SEGREDO-INTEIRO", bruto)


if __name__ == "__main__":
    unittest.main()
