"""O freio contra força bruta: teto, espera que cresce e prova de trabalho.

Um painel preso ao loopback não precisa disso. Um painel atrás de um túnel
precisa — e o túnel é um botão que o operador aperta quando quiser, então o
freio tem de já estar instalado quando ele apertar.
"""

import unittest

from litellm_rtksync import protection


class WindowCap(unittest.TestCase):
    def setUp(self):
        protection.clear_after_success("10.0.0.1")

    def test_up_to_the_cap_passes(self):
        for _ in range(protection.ATTEMPTS_PER_WINDOW):
            allowed, _ = protection.register_attempt("10.0.0.1")
            self.assertTrue(allowed)

    def test_over_the_cap_asks_to_wait(self):
        for _ in range(protection.ATTEMPTS_PER_WINDOW):
            protection.register_attempt("10.0.0.1")
        allowed, retry_after = protection.register_attempt("10.0.0.1")
        self.assertFalse(allowed)
        self.assertGreater(retry_after, 0, "o 429 precisa dizer QUANTO esperar")

    def test_one_address_does_not_block_another(self):
        """Senão um único atacante derruba o acesso de todo mundo."""
        for _ in range(protection.ATTEMPTS_PER_WINDOW + 5):
            protection.register_attempt("10.0.0.1")
        allowed, _ = protection.register_attempt("10.0.0.2")
        self.assertTrue(allowed)
        protection.clear_after_success("10.0.0.2")


class GrowingDelay(unittest.TestCase):
    def setUp(self):
        protection.clear_after_success("10.0.0.3")

    def test_no_failure_no_delay(self):
        self.assertEqual(protection.failure_delay("10.0.0.3"), 0.0)

    def test_each_failure_doubles_the_delay(self):
        protection.record_failure("10.0.0.3")
        one = protection.failure_delay("10.0.0.3")
        protection.record_failure("10.0.0.3")
        two = protection.failure_delay("10.0.0.3")
        self.assertGreater(two, one)

    def test_delay_is_capped(self):
        """Sem teto, o processo ficaria preso segurando a resposta."""
        for _ in range(40):
            protection.record_failure("10.0.0.3")
        self.assertLessEqual(
            protection.failure_delay("10.0.0.3"), protection.MAX_DELAY_SECONDS
        )

    def test_right_password_clears_suspicion(self):
        for _ in range(5):
            protection.record_failure("10.0.0.3")
        protection.clear_after_success("10.0.0.3")
        self.assertEqual(protection.failure_delay("10.0.0.3"), 0.0)


class ProofOfWork(unittest.TestCase):
    def setUp(self):
        protection.clear_after_success("10.0.0.4")

    def test_only_required_after_some_failures(self):
        self.assertFalse(protection.needs_challenge("10.0.0.4"))
        for _ in range(protection.FAILURES_BEFORE_CHALLENGE):
            protection.record_failure("10.0.0.4")
        self.assertTrue(protection.needs_challenge("10.0.0.4"))

    def test_correct_answer_passes(self):
        challenge = protection.new_challenge()
        details = protection.challenge_details(challenge)
        self.assertIsNotNone(details)
        self.assertTrue(protection.answer_matches(challenge, details["target"]))

    def test_wrong_answer_fails(self):
        challenge = protection.new_challenge()
        self.assertFalse(protection.answer_matches(challenge, "opcao_invalida_xyz"))

    def test_same_answer_cannot_be_used_twice(self):
        """Sem consumo, um bot resolveria uma vez e repetiria para sempre."""
        challenge = protection.new_challenge()
        details = protection.challenge_details(challenge)
        self.assertTrue(protection.answer_matches(challenge, details["target"]))
        self.assertFalse(protection.answer_matches(challenge, details["target"]))

    def test_made_up_challenge_fails(self):
        self.assertFalse(protection.answer_matches("desafio-que-nunca-emiti", "key"))

    def test_empty_input_does_not_crash(self):
        for challenge, response in (("", ""), ("x", ""), ("", "y")):
            self.assertFalse(protection.answer_matches(challenge, response))

    def test_challenge_details_include_options_and_valid_target(self):
        challenge = protection.new_challenge()
        details = protection.challenge_details(challenge)
        self.assertEqual(len(details["options"]), protection.DIFFICULTY)
        self.assertIn(details["target"], details["options"])


class GrowingDifficulty(unittest.TestCase):
    """Mais falhas aumentam o número de opções para reduzir chance de acerto ao acaso."""

    def setUp(self):
        protection.clear_after_success("10.0.0.9")

    def test_a_clean_client_pays_the_minimum(self):
        self.assertEqual(protection.difficulty_for("10.0.0.9"), protection.DIFFICULTY)

    def test_persisting_costs_more(self):
        for _ in range(protection.FAILURES_BEFORE_CHALLENGE + 6):
            protection.record_failure("10.0.0.9")
        self.assertGreater(
            protection.difficulty_for("10.0.0.9"),
            protection.DIFFICULTY,
            "quem insiste tem de pagar mais caro a cada bloco de falhas",
        )

    def test_difficulty_is_capped(self):
        for _ in range(200):
            protection.record_failure("10.0.0.9")
        self.assertLessEqual(
            protection.difficulty_for("10.0.0.9"), protection.MAX_DIFFICULTY
        )

    def test_new_challenge_respects_option_count(self):
        challenge = protection.new_challenge(option_count=6)
        details = protection.challenge_details(challenge)
        self.assertEqual(len(details["options"]), 6)
        self.assertIn(details["target"], details["options"])


class ClientAddress(unittest.TestCase):
    def test_ignores_the_source_port(self):
        """A porta muda a cada conexão; contar por ela não limitaria nada."""
        self.assertEqual(protection.client_ip(("192.168.0.7", 54321)), "192.168.0.7")

    def test_odd_input_does_not_crash(self):
        self.assertEqual(protection.client_ip(None), "desconhecido")


class RefusedAttemptsAreNotRecorded(unittest.TestCase):
    """A flood from one address costs nothing more and does not keep its window shut."""

    ADDRESS = "10.0.0.7"

    def setUp(self):
        protection.clear_after_success(self.ADDRESS)

    def test_the_marks_stop_at_the_ceiling(self):
        for _ in range(protection.ATTEMPTS_PER_WINDOW * 5):
            protection.register_attempt(self.ADDRESS, now=1000.0)
        self.assertEqual(len(protection._attempts[self.ADDRESS]), protection.ATTEMPTS_PER_WINDOW)

    def test_a_flood_does_not_keep_the_window_shut(self):
        for second in range(200):
            protection.register_attempt(self.ADDRESS, now=1000.0 + second)
        later = 1000.0 + protection.WINDOW_SECONDS + 1
        self.assertEqual(protection.register_attempt(self.ADDRESS, now=later), (True, 0))

    def test_only_the_first_refusal_is_worth_a_log_line(self):
        for _ in range(protection.ATTEMPTS_PER_WINDOW):
            protection.register_attempt(self.ADDRESS, now=1000.0)
        first = []
        for _ in range(3):
            protection.register_attempt(self.ADDRESS, now=1000.0)
            first.append(protection.just_went_over_the_cap(self.ADDRESS))
        self.assertEqual(first, [True, False, False])


if __name__ == "__main__":
    unittest.main()
