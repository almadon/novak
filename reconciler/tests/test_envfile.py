import tempfile
import unittest
from pathlib import Path

from reconciler import envfile

EXAMPLE = ["# Port", "PORT=1", "", "# The key", "API_KEY=set-in-keychain", "", "# Bind", "BIND=", ""]


class EnvFile(unittest.TestCase):
    def test_adopt_leaves_secrets_out_when_they_live_elsewhere(self):
        env = ["PORT=2", ""]
        for _ in range(3):
            env, _added = envfile.adopt(env, EXAMPLE, set(), True)
        self.assertNotIn("# The key", env)
        self.assertEqual(env.count("# Bind"), 1)
        self.assertEqual(env.count(envfile.HEADER), 1)

    def test_adopt_keeps_the_placeholder_on_a_keychain_host(self):
        _env, added = envfile.adopt(["PORT=2"], EXAMPLE, set(), False)
        self.assertEqual(added, ["API_KEY", "BIND"])

    def test_check_names_problems_without_values(self):
        out = "\n".join(envfile.check(["PORT=1", "]633;C junk", "PORT=2", "API_KEY=hunter2", "A=x\x1by"], set(), True))
        for part in ("line 2 is not", "PORT is set twice", "API_KEY looks like a secret", "control characters"):
            self.assertIn(part, out)
        self.assertNotIn("hunter2", out)

    def test_tidy_keeps_values_and_own_comments_once(self):
        env = ["# mine", "EXTRA=9", envfile.HEADER, "# The key", "# The key", "# why", "PORT=2", "PORT=3", "BIND=x"]
        out = envfile.tidy(env, EXAMPLE, set(), True)
        self.assertEqual(envfile.settings(out), {"PORT": "3", "BIND": "x", "EXTRA": "9"})
        self.assertEqual(out.count("# The key"), 1)
        self.assertLess(out.index("# why"), out.index("PORT=3"))
        self.assertLess(out.index("# mine"), out.index("EXTRA=9"))
        self.assertEqual(envfile.tidy(out, EXAMPLE, set(), True), out)

    def test_tidy_puts_a_setting_the_example_only_offers_in_its_section(self):
        example = EXAMPLE + ["# Where", "# DATA_DIR=", "", "# Next", "NEXT=1", ""]
        out = envfile.tidy(["PORT=2", "DATA_DIR=/x", "NEXT=3"], example, set(), True)
        self.assertEqual(out.index("DATA_DIR=/x"), out.index("# Where") + 1)
        self.assertNotIn("# DATA_DIR=", out)
        self.assertNotIn(envfile.OWN, out)
        self.assertEqual(envfile.tidy(out, example, set(), True), out)

    def test_tidy_refuses_a_line_it_cannot_read(self):
        with self.assertRaises(ValueError):
            envfile.tidy(["junk"], EXAMPLE, set(), True)

    def test_tidy_writes_a_private_backup(self):
        with tempfile.TemporaryDirectory() as d:
            env, ex = Path(d, ".env"), Path(d, "ex")
            env.write_text("PORT=2\n")
            ex.write_text("\n".join(EXAMPLE))
            self.assertEqual(envfile.main(["tidy", str(env), str(ex), "--secrets-file"]), 0)
            backup = Path(d, ".env.before-tidy")
            self.assertEqual(backup.read_text(), "PORT=2\n")
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
