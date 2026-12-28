"""The notice about the recovery credential says the truth about the file.

Measured against a gateway whose data folder belongs to another uid: the log
told the operator to read a file that had never been written.
"""

import os
import tempfile
import unittest

from litellm_rtksync.cli import aviso_de_recuperacao


class RecoveryNoticeCase(unittest.TestCase):
    def test_a_saved_credential_points_at_the_file(self):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, ".dashboard_recovery")
        with open(path, "w", encoding="utf-8") as f:
            f.write("fake-recovery-hash")
        notice = aviso_de_recuperacao(path, "fake-recovery-hash") % path
        self.assertIn("cat " + path, notice)
        self.assertIn('Leia com', notice)
        self.assertNotIn('não foi possível', notice)

    def test_a_credential_that_was_not_saved_is_not_announced_as_readable(self):
        path = os.path.join(tempfile.mkdtemp(), "missing-folder", ".dashboard_recovery")
        notice = aviso_de_recuperacao(path, "fake-recovery-hash") % path
        self.assertIn('não foi possível', notice)
        self.assertIn(path, notice)
        self.assertNotIn("docker exec", notice)
        self.assertIn("DATA_DIR", notice)
        self.assertIn("DASHBOARD_RECOVERY_HASH", notice)

    def test_a_file_left_by_someone_else_is_not_this_credential(self):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, ".dashboard_recovery")
        with open(path, "w", encoding="utf-8") as f:
            f.write("another-fake-hash")
        self.assertIn('não foi possível', aviso_de_recuperacao(path, "fake-recovery-hash") % path)

    def test_the_credential_itself_never_appears_in_the_notice(self):
        path = os.path.join(tempfile.mkdtemp(), ".dashboard_recovery")
        self.assertNotIn("fake-recovery-hash", aviso_de_recuperacao(path, "fake-recovery-hash") % path)


if __name__ == "__main__":
    unittest.main()
