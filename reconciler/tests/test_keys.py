"""`novak key` and `novak role` (decision #89)."""
import contextlib
import io
import json
import os
import re
import stat
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "reconciler"))
sys.path.insert(0, str(REPO / "gateway"))
import keys  # noqa: E402
import people  # noqa: E402
from novak_gateway import directory  # noqa: E402
from novak_gateway.auth import AuthError, authenticate  # noqa: E402


class KeyCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        reg = Path(self.tmp.name)
        (reg / "people.yaml").write_text(yaml.safe_dump({"people": {
            "tmeuze": {"names": ["tmeuze"], "entries": ["code-memory-tmeuze", "hindsight-tmeuze"], "key_sha256": "x"},
            "ushy": {"names": ["ushy"], "entries": []}}}))
        (reg / "gateway.yaml").write_text("gateway: {}\n")
        self.reg = reg
        old = (people.PEOPLE, people.GATEWAY)
        people.PEOPLE, people.GATEWAY = reg / "people.yaml", reg / "gateway.yaml"
        self.addCleanup(lambda: setattr(people, "PEOPLE", old[0]) or setattr(people, "GATEWAY", old[1]))

    def run_cmd(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stderr(out), contextlib.redirect_stdout(out):
            keys.main(list(argv))
        return out.getvalue()

    def create(self, role="code-memory", person="tmeuze", *more):
        said = self.run_cmd("create", person, "--role", role, "--label", "Cursor on laptop", *more)
        return re.search(r"Made (k-\w+)", said).group(1), re.search(r"copy it now\):\n  (\S+)", said).group(1), said

    def login(self, secret):
        return authenticate(directory.load(self.reg), {"Authorization": f"Bearer {secret}"}, None)

    def test_a_new_key_works_with_its_role_and_only_its_hash_is_kept(self):
        kid, secret, said = self.create()
        me = self.login(secret)
        self.assertEqual((me.name, me.role.name, me.via), ("tmeuze", "code-memory", f"key:{kid}"))
        path = self.reg / "keys.yaml"
        self.assertNotIn(secret, path.read_text())
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)
        self.assertEqual(said.count(secret), 1)
        self.assertIn("Reaches entries: code-memory-tmeuze;", said)
        self.assertNotIn(secret, self.run_cmd("list"))

    def test_rotate_replaces_the_secret_and_revoke_turns_it_off(self):
        kid, first, _ = self.create()
        said = self.run_cmd("rotate", kid)
        second = re.search(r"copy it now\):\n  (\S+)", said).group(1)
        with self.assertRaises(AuthError):
            self.login(first)
        self.assertEqual(self.login(second).role.name, "code-memory")
        self.run_cmd("revoke", kid)
        with self.assertRaises(AuthError):
            self.login(second)
        self.assertIn("revoked", self.run_cmd("list"))
        with self.assertRaises(SystemExit):
            self.run_cmd("rotate", kid)                              # revoked stays revoked

    def test_a_role_with_nothing_to_reach_says_so(self):
        self.assertIn("warning: ushy has no entry", self.create("code-memory", "ushy")[2])

    def test_bad_requests_make_nothing(self):
        for argv in (("create", "nobody", "--role", "personal", "--label", "x"),
                     ("create", "tmeuze", "--role", "admin", "--label", "x"),
                     ("create", "tmeuze", "--role", "personal", "--label", "  "),
                     ("create", "tmeuze", "--role", "personal", "--label", "a\nb"),
                     ("create", "tmeuze", "--role", "personal", "--label", "x", "--expires", "2000-01-01"),
                     ("create", "tmeuze", "--role", "personal", "--label", "x", "--expires", "later"),
                     ("revoke", "k-none"), ("role", "show", "none")):
            with self.assertRaises(SystemExit, msg=argv):
                self.run_cmd(*argv)
        self.assertFalse((self.reg / "keys.yaml").exists())

    def test_an_unreadable_file_is_never_overwritten(self):
        (self.reg / "keys.yaml").write_text("keys: [oops\n")
        with self.assertRaises(SystemExit):
            self.create()
        self.assertEqual((self.reg / "keys.yaml").read_text(), "keys: [oops\n")

    def test_list_shows_expiry_last_use_and_the_older_keys(self):
        kid, _, _ = self.create("personal", "tmeuze", "--expires", "30d")
        os.environ["NOVAK_KEY_USE"] = json.dumps({kid: 0})
        self.addCleanup(os.environ.pop, "NOVAK_KEY_USE", None)
        said = self.run_cmd("list")
        self.assertRegex(said, r"active until \d{4}-\d\d-\d\d")
        self.assertRegex(said, r"last used (1969|1970)")
        self.assertIn("older single key of tmeuze", said)
        os.environ["NOVAK_KEY_USE"] = ""
        self.assertIn("unknown (gateway not answering)", self.run_cmd("list"))

    def test_roles_can_be_listed_and_shown(self):
        self.assertIn("house-control", self.run_cmd("role"))
        self.assertIn("code_memory_*__recall", self.run_cmd("role", "show", "code-memory"))


if __name__ == "__main__":
    unittest.main()
