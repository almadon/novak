import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "reconciler"))
import registry_sync as rs  # noqa: E402


class RegistrySyncTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        (self.root / "repo" / "registry").mkdir(parents=True)
        (self.root / "home" / "registry").mkdir(parents=True)
        self.template, self.live, self.seed = rs.paths({"NOVAK_HOME": str(self.root / "home")}, self.root / "repo")
        self.template.write_text("v1\n")
        self.lines = []

    def do(self, command):
        return rs.run(command, self.template, self.live, self.seed, out=self.lines.append)

    def backups(self):
        return [p.read_text() for p in self.live.parent.glob("openwebui.yaml.bak-*")]

    def test_a_first_run_copies_the_file(self):
        self.assertEqual(self.do("sync"), 0)
        self.assertEqual(self.live.read_text(), "v1\n")
        self.assertEqual(self.seed.read_text(), "v1\n")

    def test_an_unedited_copy_follows_the_repository_and_keeps_a_backup(self):
        self.do("sync")
        self.template.write_text("v2\n")
        self.assertEqual(self.do("status"), 1)
        self.assertEqual(self.live.read_text(), "v1\n")  # status changes nothing
        self.assertEqual(self.do("sync"), 0)
        self.assertEqual(self.live.read_text(), "v2\n")
        self.assertEqual(self.backups(), ["v1\n"])

    def test_an_edited_copy_is_left_alone_and_reported(self):
        self.do("sync")
        self.live.write_text("mine\n")
        self.assertEqual(self.do("sync"), 0)  # nothing new upstream: no warning
        self.template.write_text("v2\n")
        self.assertEqual(self.do("sync"), 1)
        self.assertEqual(self.live.read_text(), "mine\n")
        self.assertIn("OUT OF DATE", self.lines[-1])
        self.assertEqual(self.do("sync"), 1)  # still reported the next time

    def test_a_host_from_before_the_record_existed_is_reported_not_overwritten(self):
        self.live.write_text("old\n")
        self.assertEqual(self.do("sync"), 1)
        self.assertEqual(self.live.read_text(), "old\n")
        self.assertFalse(self.seed.exists())

    def test_a_matching_copy_from_before_the_record_is_adopted(self):
        self.live.write_text("v1\n")
        self.assertEqual(self.do("sync"), 0)
        self.template.write_text("v2\n")
        self.do("sync")
        self.assertEqual(self.live.read_text(), "v2\n")

    def test_keep_silences_the_warning_until_the_repository_changes_again(self):
        self.live.write_text("mine\n")
        self.assertEqual(self.do("keep"), 0)
        self.assertEqual(self.do("sync"), 0)
        self.assertEqual(self.live.read_text(), "mine\n")
        self.template.write_text("v2\n")
        self.assertEqual(self.do("sync"), 1)

    def test_reset_takes_the_repository_version_and_keeps_the_old_one(self):
        self.live.write_text("mine\n")
        self.assertEqual(self.do("reset"), 0)
        self.assertEqual(self.live.read_text(), "v1\n")
        self.assertEqual(self.backups(), ["mine\n"])


if __name__ == "__main__":
    unittest.main()
