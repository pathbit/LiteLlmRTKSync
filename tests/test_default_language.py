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
from litellm_rtksync.logs import (LOG_FILE_NAME, NEW_INSTALL_MARKER, earlier_release_log, purge_expired_logs,
                                  reset_logging, setup_logging)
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

    def run_once(self, **extra):
        # A closed local port: the cycle fails at once instead of waiting for a proxy.
        environment = {"DATA_DIR": self.folder, "LOG_DIR": os.path.join(self.folder, "logs"), **extra,
                       "LITELLM_URL": "http://127.0.0.1:9"}
        # Each run is a new process: its logger is configured from scratch.
        reset_logging()
        self.addCleanup(reset_logging)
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

    def test_an_earlier_release_that_left_only_its_log_records_portuguese(self):
        # With DASHBOARD_RECOVERY_HASH set and the dashboard never opened,
        # releases up to 1.1.0 wrote no state file: only the log.
        logs = os.path.join(self.folder, "logs")
        os.makedirs(logs)
        with open(os.path.join(logs, LOG_FILE_NAME), "w", encoding="utf-8") as stored:
            stored.write("[2026-12-27 10:00:00] [INFO] a line of an earlier release\n")
        self.run_once(DASHBOARD_RECOVERY_HASH="0" * 64)
        self.assertFalse(os.path.exists(os.path.join(self.folder, RECOVERY_FILE_NAME)))
        self.assertEqual(get_preference(self.prefs, "language"), "pt")

    def test_a_new_installation_with_its_own_recovery_credential_stays_english(self):
        self.run_once(DASHBOARD_RECOVERY_HASH="0" * 64)
        self.run_once(DASHBOARD_RECOVERY_HASH="0" * 64)
        self.assertEqual(get_preference(self.prefs, "language"), "en")


class LogOfAnEarlierRelease(unittest.TestCase):
    """Releases up to 1.1.0 may have left nothing but their log."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.logs = os.path.join(temporary.name, "logs")
        self.data = os.path.join(temporary.name, "data")
        environment = mock.patch.dict(os.environ, {"LOG_DIR": self.logs, "LOG_TO_STDOUT": "0"})
        environment.start()
        self.addCleanup(environment.stop)
        self.addCleanup(reset_logging)

    def start_process(self):
        reset_logging()
        setup_logging()

    def leave(self, name):
        os.makedirs(self.logs, exist_ok=True)
        with open(os.path.join(self.logs, name), "w", encoding="utf-8") as stored:
            stored.write("a line of an earlier release\n")

    def test_without_a_log_there_is_nothing_to_go_by(self):
        self.assertEqual(earlier_release_log(), "")

    def test_an_earlier_log_stays_one_after_this_release_appends_to_it(self):
        self.leave(LOG_FILE_NAME)
        self.assertEqual(earlier_release_log(), self.logs)
        self.start_process()
        self.assertEqual(earlier_release_log(), self.logs)

    def test_a_rotated_log_counts_too(self):
        self.leave(LOG_FILE_NAME + ".2026-12-27")
        self.start_process()
        self.assertEqual(earlier_release_log(), self.logs)

    def test_the_log_this_release_starts_does_not_count(self):
        self.start_process()
        self.start_process()
        self.assertEqual(earlier_release_log(), "")

    def test_the_purge_of_old_logs_keeps_the_marker(self):
        self.start_process()
        marker = os.path.join(self.logs, NEW_INSTALL_MARKER)
        os.utime(marker, (0, 0))
        purge_expired_logs(self.logs, 1)
        self.assertTrue(os.path.exists(marker))

    def test_a_restart_before_the_data_folder_exists_stays_english(self):
        prefs = os.path.join(self.data, PREFS_FILE_NAME)
        for _ in range(2):
            self.start_process()
            record = settle_language(prefs, earlier_release_log())
            self.assertFalse(record())
        os.mkdir(self.data)
        self.assertTrue(record())
        self.assertEqual(get_preference(prefs, "language"), "en")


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
