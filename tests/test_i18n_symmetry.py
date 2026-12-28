"""Os três catálogos de tradução têm de ter exatamente as mesmas chaves.

Uma chave acrescentada só em inglês não quebra nada: `translate` cai no inglês
em silêncio, e a tela aparece meio traduzida para quem escolheu português ou
espanhol. Ninguém revisa isso num diff — o catálogo é longo e a falta é uma
linha que não existe.

Também confere os marcadores de interpolação: `cron.result_line` recebe
`inspected`, `findings` e `duration`, e uma tradução que troque um nome desses
devolve o texto sem substituir, sem erro nenhum.
"""

import re
import unittest

from litellm_rtksync.i18n import DEFAULT_LANGUAGE, LANGUAGES, TRANSLATIONS

RX_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


class TestSymmetricCatalogs(unittest.TestCase):
    def test_every_language_declares_the_same_keys(self):
        reference = set(TRANSLATIONS[DEFAULT_LANGUAGE])
        for language in LANGUAGES:
            with self.subTest(language=language):
                missing_vars = sorted(reference - set(TRANSLATIONS[language]))
                extra_vars = sorted(set(TRANSLATIONS[language]) - reference)
                self.assertEqual(missing_vars, [], f"chaves ausentes em {language}")
                self.assertEqual(extra_vars, [], f"chaves só em {language}")

    def test_every_translation_keeps_the_same_placeholders(self):
        for key, text in TRANSLATIONS[DEFAULT_LANGUAGE].items():
            expected_value = set(RX_PLACEHOLDER.findall(text))
            for language in LANGUAGES:
                if language == DEFAULT_LANGUAGE:
                    continue
                with self.subTest(key=key, language=language):
                    self.assertEqual(
                        set(RX_PLACEHOLDER.findall(TRANSLATIONS[language][key])),
                        expected_value,
                        f"marcadores diferentes em {language}:{key}",
                    )


if __name__ == "__main__":
    unittest.main()
