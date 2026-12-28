"""The three translation catalogs must have exactly the same keys.

A key added only in English breaks nothing: `translate` silently falls back to
English, and the screen shows up half translated for whoever chose Portuguese or
Spanish. Nobody reviews that in a diff — the catalog is long and what is missing
is a line that does not exist.

It also checks the interpolation markers: `cron.result_line` receives
`inspected`, `findings` and `duration`, and a translation that changes one of
those names returns the text without substituting, with no error at all.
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
