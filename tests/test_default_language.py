"""Which language an installation gets when nobody has chosen one.

A new installation starts in English. One that was already there when the default
changed keeps Portuguese. The choice is made before anything opens the preference
database, because opening it creates it.
"""

import os
import tempfile
import unittest
from datetime import datetime
from unittest import mock

from litellm_rtksync import cli
from litellm_rtksync.auth import RECOVERY_FILE_NAME
from litellm_rtksync.i18n import translate
from litellm_rtksync.prefs import PREFS_FILE_NAME, get_preference, set_preference, settle_language
from litellm_rtksync.render import render_timestamp_cell


class SettleLanguage(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = temporary.name
        self.prefs = os.path.join(self.folder, PREFS_FILE_NAME)
        self.recovery = os.path.join(self.folder, RECOVERY_FILE_NAME)

    def language(self):
        return get_preference(self.prefs, "language")

    def test_a_new_installation_starts_in_english(self):
        settle_language(self.prefs, self.recovery)
        self.assertEqual(self.language(), "en")

    def test_a_database_without_a_language_keeps_portuguese(self):
        set_preference(self.prefs, "dashboard_user", "ana")
        settle_language(self.prefs, self.recovery)
        self.assertEqual(self.language(), "pt")

    def test_another_file_of_an_earlier_run_also_keeps_portuguese(self):
        with open(self.recovery, "w", encoding="utf-8") as stored:
            stored.write("saved by an earlier run")
        settle_language(self.prefs, self.recovery)
        self.assertEqual(self.language(), "pt")

    def test_a_chosen_language_is_kept(self):
        set_preference(self.prefs, "language", "es")
        settle_language(self.prefs, self.recovery)
        self.assertEqual(self.language(), "es")

    def test_nothing_is_created_before_the_data_folder_exists(self):
        folder = os.path.join(self.folder, "not-yet")
        prefs = os.path.join(folder, PREFS_FILE_NAME)
        record = settle_language(prefs)
        self.assertFalse(record())
        self.assertFalse(os.path.exists(folder))
        # The folder appears and something else opens the database first: the
        # installation is still a new one.
        os.mkdir(folder)
        get_preference(prefs, "dashboard_user")
        self.assertTrue(record())
        self.assertEqual(get_preference(prefs, "language"), "en")


class CommandLineStartup(unittest.TestCase):
    """`main` settles the language before it writes the recovery credential."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = temporary.name
        self.prefs = os.path.join(self.folder, PREFS_FILE_NAME)

    def run_once(self):
        # A closed local port: the cycle fails at once instead of waiting for a proxy.
        environment = {"DATA_DIR": self.folder, "LOG_DIR": os.path.join(self.folder, "logs"),
                       "LITELLM_URL": "http://127.0.0.1:9"}
        arguments = [cli.__name__, "--once", "--no-web"]
        with mock.patch.dict(os.environ, environment), mock.patch("sys.argv", arguments), \
                mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            try:
                cli.main()
            except SystemExit:
                pass  # there is no gateway to synchronize with

    def test_the_first_run_of_a_new_installation_records_english(self):
        self.run_once()
        self.assertTrue(os.path.exists(os.path.join(self.folder, RECOVERY_FILE_NAME)))
        self.assertEqual(get_preference(self.prefs, "language"), "en")
        self.run_once()
        self.assertEqual(get_preference(self.prefs, "language"), "en")

    def test_an_installation_that_was_already_there_records_portuguese(self):
        with open(os.path.join(self.folder, RECOVERY_FILE_NAME), "w", encoding="utf-8") as stored:
            stored.write("saved by an earlier release")
        self.run_once()
        self.assertEqual(get_preference(self.prefs, "language"), "pt")


class TableDates(unittest.TestCase):
    """The short date of a table cell follows the language of the page."""

    def test_the_cell_uses_the_date_order_of_the_language(self):
        moment = datetime(2026, 12, 28, 10, 5)
        self.assertNotEqual(translate("format.short_datetime", "en"),
                            translate("format.short_datetime", "pt"))
        for lang in ("en", "pt", "es"):
            expected = moment.strftime(translate("format.short_datetime", lang))
            self.assertIn(expected, render_timestamp_cell(moment.isoformat(), lang, "bi-clock"))


if __name__ == "__main__":
    unittest.main()
