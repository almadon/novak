import os
import re
import subprocess
import unittest

from reconciler.tests.test_update import Deployment


def run(d, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "FORCE_COLOR")}
    env.update({"PATH": f"{d.shim}:{os.environ['PATH']}", "NOVAK_HOME": str(d.home), "NOVAK_SECRETS_PLATFORM": "Linux"})
    r = subprocess.run([str(d.checkout / "scripts" / "novak"), *args], capture_output=True, text=True, env=env, timeout=120)
    return r.returncode, re.sub(r"\x1b\[[0-9;]*m", "", r.stdout + r.stderr)


class PruneBackups(unittest.TestCase):
    def make(self, d, n):
        for i in range(n):
            (d.home / f".env.bak-20261201-0000{i:02d}").write_text("old")
            (d.home / f"secrets.env.bak-20261201-0000{i:02d}").write_text("old")
        for named in (".env.bak-before-console", ".env.before-tidy"):
            (d.home / named).write_text("mine")

    def left(self, d, prefix):
        return sorted(p.name for p in d.home.glob(prefix + ".bak-2*"))

    def test_keeps_the_newest_five_of_each_and_never_a_named_backup(self):
        d = Deployment(self)
        self.make(d, 8)
        code, out = run(d, "config", "prune")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.left(d, ".env"), [f".env.bak-20261201-0000{i:02d}" for i in range(3, 8)])
        self.assertEqual(len(self.left(d, "secrets.env")), 5)
        self.assertIn("Removed 6", out)
        self.assertTrue((d.home / ".env.bak-before-console").exists())
        self.assertTrue((d.home / ".env.before-tidy").exists())
        self.assertIn("left alone", out)

    def test_keep_option_and_nothing_to_do(self):
        d = Deployment(self)
        self.make(d, 4)
        code, out = run(d, "config", "prune", "--keep", "2")
        self.assertEqual((code, len(self.left(d, ".env"))), (0, 2), out)
        code, out = run(d, "config", "prune", "--keep", "2")
        self.assertIn("Nothing to remove", out)
        code, out = run(d, "config", "prune", "--keep", "x")
        self.assertNotEqual(code, 0)

    def test_adopt_prunes_too(self):
        d = Deployment(self)
        self.make(d, 8)
        env = d.home / ".env"
        env.write_text("\n".join(l for l in env.read_text().splitlines() if not l.startswith("HERMES_PORT=")) + "\n")
        code, out = run(d, "adopt", "--no-pull")
        self.assertEqual(code, 0, out)
        self.assertLessEqual(len(self.left(d, ".env")), 5)
        self.assertEqual(len(self.left(d, "secrets.env")), 5)


if __name__ == "__main__":
    unittest.main()
