"""Preferences that belong together are saved in one transaction: all of them or none."""

import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from litellm_rtksync import auth, prefs, sso  # noqa: E402


def refuse(path: str, key: str) -> None:
    """Makes the database refuse one key, as a full disk would in the middle of a save."""
    prefs.set_preference(path, "language", "pt")  # creates the table
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TRIGGER refuse BEFORE INSERT ON ui_preferences WHEN NEW.key = '%s' "
        "BEGIN SELECT RAISE(ABORT, 'refused'); END" % key
    )
    conn.commit()
    conn.close()


class SavedTogether(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, prefs.PREFS_FILE_NAME)

    def test_sso_settings_are_all_written_or_none(self):
        self.assertTrue(sso.gravar(self.path, {sso.CHAVE_PROVEDOR: "", "sso.issuer": "https://old.example"}))
        refuse(self.path, "sso.client_id")

        self.assertFalse(sso.gravar(self.path, {
            sso.CHAVE_PROVEDOR: "oidc",
            "sso.issuer": "https://new.example",
            "sso.client_id": "panel",
        }))

        self.assertEqual(prefs.get_preference(self.path, sso.CHAVE_PROVEDOR), "")
        self.assertEqual(prefs.get_preference(self.path, "sso.issuer"), "https://old.example")

    def test_user_and_password_hash_change_together(self):
        self.assertTrue(auth.write_db_credentials(self.path, "first", "First-password-1!"))
        before = auth.read_db_credentials(self.path)
        refuse(self.path, auth.AUTH_PASSWORD_KEY)

        self.assertFalse(auth.write_db_credentials(self.path, "second", "Second-password-2!"))

        self.assertEqual(auth.read_db_credentials(self.path), before)


if __name__ == "__main__":
    unittest.main()
