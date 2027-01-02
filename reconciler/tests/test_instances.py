import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "reconciler" / "instances.py"


class Home:
    def __init__(self, test, env_extra=""):
        self.dir = Path(tempfile.mkdtemp())
        test.addCleanup(lambda: __import__("shutil").rmtree(self.dir, ignore_errors=True))
        (self.dir / "registry").mkdir()
        self.reg = self.dir / "registry" / "mcp-servers.yaml"
        self.reg.write_text((REPO / "registry" / "mcp-servers.yaml").read_text())
        (self.dir / ".env").write_text("HOST_NAME=spire\n" + env_extra)

    def run(self, *args, stdin=""):
        env = {**os.environ, "NOVAK_HOME": str(self.dir)}
        return subprocess.run([sys.executable, str(SCRIPT), *args], input=stdin,
                              capture_output=True, text=True, env=env)

    def entries(self):
        return {e["name"]: e for e in yaml.safe_load(self.reg.read_text())["servers"]}


class AddTests(unittest.TestCase):
    def test_hindsight_bank_added_with_comments_intact(self):
        h = Home(self)
        before = h.reg.read_text()
        r = h.run("add", "--kind", "hindsight", "--name", "bob", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        after = h.reg.read_text()
        self.assertTrue(after.startswith(before))          # nothing above was rewritten
        e = h.entries()["hindsight-bob"]
        self.assertTrue(e["url"].endswith("/mcp/bob/"))
        self.assertEqual((e["auth"], e["clients"]), ("HINDSIGHT_API_KEY", ["open-webui"]))
        self.assertEqual(e["risk"]["level"], "elevated")
        self.assertIn("accepted_on", e["risk"])
        self.assertEqual(r.stdout.strip(), "SECRETS:")       # same tenant key, no new secret
        self.assertEqual(len(list(h.dir.glob("registry/*.bak-*"))), 1)

    def test_voice_safe_bank_goes_to_home_assistant(self):
        h = Home(self)
        h.run("add", "--kind", "hindsight", "--name", "kitchen", "--set", "voice_safe=y", "--yes")
        e = h.entries()["hindsight-kitchen"]
        self.assertEqual(e["clients"], ["home-assistant"])
        self.assertEqual(len(e["risk"]["why"]), 1)           # no "personal memories" warning

    def test_new_bank_copies_the_host_of_an_existing_one(self):
        h = Home(self)
        text = h.reg.read_text().replace("http://EDIT-ME:8888/mcp/alice/", "http://100.64.0.9:13403/mcp/alice/")
        h.reg.write_text(text)
        h.run("add", "--kind", "hindsight", "--name", "bob", "--yes")
        self.assertEqual(h.entries()["hindsight-bob"]["url"], "http://100.64.0.9:13403/mcp/bob/")

    def test_duplicate_is_refused_and_registry_untouched(self):
        h = Home(self)
        r = h.run("add", "--kind", "hindsight", "--name", "alice", "--yes")
        self.assertEqual(r.returncode, 1)
        self.assertIn("already exists", r.stderr)
        self.assertEqual(h.reg.read_text(), (REPO / "registry" / "mcp-servers.yaml").read_text())

    def test_an_account_is_named_service_instance_user(self):
        h = Home(self)
        r = h.run("add", "--kind", "outline", "--name", "alice", "--set", "instance=1", "--set", "url=https://w.example/mcp", "--yes")
        self.assertEqual(r.stdout.strip(), "SECRETS: OUTLINE_1_ALICE_API_KEY")
        e = h.entries()["outline-1-alice"]
        self.assertEqual((e["auth"], e["service"], e["instance"], e["user"]), ("OUTLINE_1_ALICE_API_KEY", "outline", "1", "alice"))
        r = h.run("add", "--kind", "tududi", "--name", "bob", "--set", "instance=tui", "--set", "url=https://t.example/api/mcp", "--yes")
        self.assertEqual(r.stdout.strip(), "SECRETS: TUDUDI_TUI_BOB_API_TOKEN")
        self.assertEqual(h.entries()["tududi-tui-bob"]["user"], "bob")

    def test_a_second_user_on_the_same_instance_reuses_its_address(self):
        h = Home(self)
        h.run("add", "--kind", "tududi", "--name", "alice", "--set", "instance=1", "--set", "url=https://t.example/api/mcp", "--yes")
        r = h.run("add", "--kind", "tududi", "--name", "bob", "--set", "instance=1", "--yes")       # no url given
        self.assertEqual(r.returncode, 0, r.stderr)
        e = h.entries()
        self.assertEqual(e["tududi-1-bob"]["url"], "https://t.example/api/mcp")
        self.assertEqual(r.stdout.strip(), "SECRETS: TUDUDI_1_BOB_API_TOKEN")

    def test_the_instance_defaults_to_the_only_one_known_or_the_next_number(self):
        h = Home(self)
        h.run("add", "--kind", "tududi", "--name", "alice", "--set", "url=https://t1.example/api/mcp", "--yes")
        self.assertIn("tududi-1-alice", h.entries())                                            # first instance is 1
        r = h.run("add", "--kind", "tududi", "--name", "bob", "--yes")                           # one known: reused
        self.assertIn("tududi-1-bob", h.entries())
        h.run("add", "--kind", "tududi", "--name", "sam", "--set", "instance=2", "--set", "url=https://t2.example/api/mcp", "--yes")
        self.assertIn("tududi-2-sam", h.entries())

    def test_the_same_account_twice_is_refused(self):
        h = Home(self)
        h.run("add", "--kind", "tududi", "--name", "bob", "--set", "instance=1", "--set", "url=https://t.example/api/mcp", "--yes")
        r = h.run("add", "--kind", "tududi", "--name", "bob", "--set", "instance=1", "--yes")
        self.assertEqual(r.returncode, 1)
        self.assertIn("already exists", r.stderr)

    def test_vikunja_instance_maps_env_and_takes_a_free_port(self):
        h = Home(self)
        r = h.run("add", "--kind", "vikunja", "--name", "partner",
                  "--set", "url=https://tasks.example", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        e = h.entries()["vikunja-1-partner"]
        used = {x["port"] for n, x in h.entries().items() if n != "vikunja-1-partner" and "port" in x}
        self.assertNotIn(e["port"], used)
        self.assertEqual(e["env"], ["VIKUNJA_URL=VIKUNJA_1_PARTNER_URL",
                                    "VIKUNJA_API_TOKEN=VIKUNJA_1_PARTNER_API_TOKEN"])
        self.assertIn("VIKUNJA_1_PARTNER_URL=https://tasks.example", (h.dir / ".env").read_text())
        self.assertEqual(r.stdout.strip(), "SECRETS: VIKUNJA_1_PARTNER_API_TOKEN")

    def test_vikunja_container_receives_the_mapped_values(self):
        h = Home(self, "VIKUNJA_1_PARTNER_URL=https://tasks.example\nVIKUNJA_1_PARTNER_API_TOKEN=tok\n")
        h.run("add", "--kind", "vikunja", "--name", "partner", "--set", "url=https://tasks.example", "--yes")
        env = {**os.environ, "NOVAK_HOME": str(h.dir)}
        out = subprocess.run([sys.executable, str(REPO / "reconciler" / "reconcile.py"), "--dry-run"],
                             capture_output=True, text=True, env=env).stdout
        svc = yaml.safe_load(out[out.index("name:"):])["services"]["vikunja-1-partner-mcp"]
        self.assertEqual(svc["environment"]["VIKUNJA_URL"], "${VIKUNJA_1_PARTNER_URL}")
        self.assertEqual(svc["environment"]["VIKUNJA_API_TOKEN"], "${VIKUNJA_1_PARTNER_API_TOKEN}")

    def test_invalid_entry_is_rolled_back(self):
        h = Home(self)
        before = h.reg.read_text()
        r = h.run("add", "--kind", "mcp", "--name", "bad", "--set", "url=not-a-url",
                  "--set", "needs_token=n", "--yes")
        self.assertEqual(r.returncode, 1)
        self.assertIn("put back", r.stderr)
        self.assertEqual(h.reg.read_text(), before)

    def test_elevated_needs_acceptance_without_yes(self):
        h = Home(self)
        r = h.run("add", "--kind", "hindsight", "--name", "bob", "--set", "voice_safe=n",
                  "--set", "base=http://hindsight:8888", "--set", "accept=n")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not accepted", r.stderr)
        self.assertNotIn("hindsight-bob", h.entries())

    def test_super_productivity_is_external_and_warns(self):
        h = Home(self)
        r = h.run("add", "--kind", "super-productivity", "--name", "home",
                  "--set", "url=http://desk.local:3876/mcp", "--set", "needs_token=n", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("no official MCP", r.stderr)
        self.assertEqual(h.entries()["super-productivity-home"]["kind"], "external")

    def test_dry_run_writes_nothing(self):
        h = Home(self)
        before = h.reg.read_text()
        r = h.run("add", "--kind", "hindsight", "--name", "bob", "--yes", "--dry-run")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(h.reg.read_text(), before)
        self.assertEqual(list(h.dir.glob("registry/*.bak-*")), [])

    def test_secret_vars_include_instance_credentials_only(self):
        h = Home(self)
        h.run("add", "--kind", "vikunja", "--name", "partner", "--set", "url=https://t.example", "--yes")
        h.run("add", "--kind", "outline", "--name", "work", "--set", "instance=1", "--set", "url=https://w.example/mcp", "--yes")
        names = h.run("secret-vars").stdout.split()
        for n in ("VIKUNJA_1_PARTNER_API_TOKEN", "OUTLINE_1_WORK_API_KEY", "HINDSIGHT_API_KEY"):
            self.assertIn(n, names)
        self.assertNotIn("VIKUNJA_1_PARTNER_URL", names)


if __name__ == "__main__":
    unittest.main()


class InstanceNameTests(unittest.TestCase):
    def test_the_name_is_asked_once_and_reused_by_the_next_account(self):
        h = Home(self)
        h.run("add", "--kind", "tududi", "--name", "alice", "--set", "instance=1", "--set", "instance_name=Family tasks",
              "--set", "url=https://t.example/api/mcp", "--yes")
        h.run("add", "--kind", "tududi", "--name", "bob", "--set", "instance=1", "--yes")
        e = h.entries()
        self.assertEqual((e["tududi-1-alice"]["instance_name"], e["tududi-1-bob"]["instance_name"]), ("Family tasks",) * 2)
        self.assertIn('alice\'s tududi account on Family tasks (instance 1) (t.example)', h.run("describe", "TUDUDI_1_ALICE_API_TOKEN").stdout)
        self.assertIn('instance 1  "Family tasks"  https://t.example/api/mcp', h.run("list").stderr)

    def test_no_name_is_fine(self):
        h = Home(self)
        h.run("add", "--kind", "tududi", "--name", "alice", "--set", "url=https://t.example/api/mcp", "--yes")
        self.assertNotIn("instance_name", h.entries()["tududi-1-alice"])

    def test_name_sets_every_entry_of_the_instance_and_clears_it_and_keeps_comments(self):
        h = Home(self)
        h.run("add", "--kind", "tududi", "--name", "alice", "--set", "url=https://t.example/api/mcp", "--yes")
        h.run("add", "--kind", "tududi", "--name", "bob", "--yes")
        h.run("add", "--kind", "tududi", "--name", "sam", "--set", "instance=2", "--set", "url=https://u.example/api/mcp", "--yes")
        comments = h.reg.read_text().count("#")
        r = h.run("name", "tududi", "1", "Family", "tasks")
        self.assertEqual(r.returncode, 0, r.stderr)
        e = h.entries()
        self.assertEqual((e["tududi-1-alice"]["instance_name"], e["tududi-1-bob"]["instance_name"]), ("Family tasks",) * 2)
        self.assertNotIn("instance_name", e["tududi-2-sam"])
        self.assertEqual(h.reg.read_text().count("#"), comments)
        h.run("name", "tududi", "1", "Renamed")
        self.assertEqual(h.entries()["tududi-1-bob"]["instance_name"], "Renamed")
        self.assertEqual(h.reg.read_text().count("instance_name"), 2)
        h.run("name", "tududi", "1")
        self.assertNotIn("instance_name", h.reg.read_text())

    def test_name_refuses_an_unknown_instance_and_a_long_name(self):
        h = Home(self)
        h.run("add", "--kind", "tududi", "--name", "alice", "--set", "url=https://t.example/api/mcp", "--yes")
        self.assertNotEqual(h.run("name", "tududi", "9", "x").returncode, 0)
        self.assertNotEqual(h.run("name", "tududi", "1", "x" * 61).returncode, 0)


class InstanceOrgTests(unittest.TestCase):
    def test_org_is_asked_once_reused_and_shown(self):
        h = Home(self)
        h.run("add", "--kind", "tududi", "--name", "alice", "--set", "org=acme", "--set", "url=https://t.example/api/mcp", "--yes")
        h.run("add", "--kind", "tududi", "--name", "bob", "--yes")
        e = h.entries()
        self.assertEqual((e["tududi-1-alice"]["org"], e["tududi-1-bob"]["org"]), ("acme",) * 2)
        self.assertIn("org acme", h.run("describe", "TUDUDI_1_BOB_API_TOKEN").stdout)
        self.assertIn("instance 1  [acme]  https://t.example/api/mcp", h.run("list").stderr)

    def test_no_org_is_fine_and_org_is_separate_from_the_name(self):
        h = Home(self)
        h.run("add", "--kind", "tududi", "--name", "alice", "--set", "url=https://t.example/api/mcp", "--yes")
        self.assertNotIn("org", h.entries()["tududi-1-alice"])
        h.run("name", "tududi", "1", "Family tasks")
        r = h.run("org", "tududi", "1", "acme")
        self.assertEqual(r.returncode, 0, r.stderr)
        e = h.entries()["tududi-1-alice"]
        self.assertEqual((e["org"], e["instance_name"]), ("acme", "Family tasks"))
        h.run("org", "tududi", "1")
        e = h.entries()["tududi-1-alice"]
        self.assertNotIn("org", e)
        self.assertEqual(e["instance_name"], "Family tasks")

    def test_org_refuses_an_unknown_instance(self):
        h = Home(self)
        h.run("add", "--kind", "tududi", "--name", "alice", "--set", "url=https://t.example/api/mcp", "--yes")
        self.assertNotEqual(h.run("org", "tududi", "9", "x").returncode, 0)


class SwitchTests(unittest.TestCase):
    def test_an_entry_is_switched_off_and_on_by_changing_one_line(self):
        h = Home(self)
        before = h.reg.read_text()
        r = h.run("disable", "brave-search")
        self.assertEqual(r.returncode, 0, r.stderr)
        off = h.reg.read_text()
        self.assertFalse(h.entries()["brave-search"]["enabled"])
        self.assertEqual(len([1 for a, b in zip(before.splitlines(), off.splitlines()) if a != b]), 1)
        self.assertEqual(len(before.splitlines()), len(off.splitlines()))     # comments and every other entry untouched
        self.assertIn("already off", h.run("disable", "brave-search").stderr)
        self.assertEqual(h.run("enable", "brave-search").returncode, 0)
        self.assertEqual(h.reg.read_text(), before)

    def test_an_entry_that_does_not_exist_is_refused_and_nothing_changes(self):
        h = Home(self)
        before = h.reg.read_text()
        for bad in ("no-such-entry", "Brave Search", "../x"):
            self.assertNotEqual(h.run("disable", bad).returncode, 0)
        self.assertEqual(h.reg.read_text(), before)

    def test_a_switch_that_leaves_the_registry_invalid_is_put_back(self):
        h = Home(self)
        h.run("add", "--kind", "tududi", "--name", "alice", "--set", "url=https://t.example/api/mcp", "--yes")
        h.run("disable", "tududi-1-alice")
        text = h.reg.read_text().replace("    risk:\n      level: elevated\n      why:", "    risk:\n      level: elevated\n      why: []\n      was:", 1)
        h.reg.write_text(text)                        # an elevated entry that no longer says why: it may not be switched on
        before = h.reg.read_text()
        r = h.run("enable", "tududi-1-alice")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(h.reg.read_text(), before)


class DescribeTests(unittest.TestCase):
    def test_describes_registry_credentials(self):
        h = Home(self)
        h.run("add", "--kind", "tududi", "--name", "bob", "--set", "url=https://t.example/api/mcp", "--yes")
        out = h.run("describe", "TUDUDI_1_BOB_API_TOKEN").stdout.strip()
        self.assertEqual(out, "bob's tududi account on instance 1 (t.example)")
        self.assertEqual(h.run("describe", "NOT_A_THING").stdout.strip(), "")


class UrlEnvTests(unittest.TestCase):
    def test_secret_url_entry_is_added_and_its_variable_is_a_secret(self):
        h = Home(self)
        r = h.run("add", "--kind", "mcp", "--name", "ha-mcp-x", "--set", "url_secret=y", "--set", "url_var=HA_MCP_X_URL",
                  "--set", "needs_token=n", "--set", "risk=dangerous", "--yes")
        self.assertEqual(r.returncode, 0, r.stderr)
        e = h.entries()["ha-mcp-x"]
        self.assertEqual((e["url_env"], "url" in e), ("HA_MCP_X_URL", False))
        self.assertEqual(r.stdout.strip(), "SECRETS: HA_MCP_X_URL")
        self.assertIn("HA_MCP_X_URL", h.run("secret-vars").stdout.split())
        self.assertEqual(h.run("describe", "HA_MCP_X_URL").stdout.strip(), "used by ha-mcp-x (MCP address)")

    def test_secret_url_and_token_are_both_collected(self):
        h = Home(self)
        r = h.run("add", "--kind", "mcp", "--name", "svc", "--set", "url_secret=y", "--set", "url_var=SVC_URL",
                  "--set", "needs_token=y", "--set", "token_var=SVC_API_TOKEN", "--yes")
        self.assertEqual(r.stdout.strip(), "SECRETS: SVC_URL SVC_API_TOKEN")


class InstancesListTests(unittest.TestCase):
    def test_list_says_which_instance_is_which_and_whose_account(self):
        h = Home(self)
        h.run("add", "--kind", "tududi", "--name", "alice", "--set", "instance=1", "--set", "url=https://tui.example/api/mcp", "--yes")
        h.run("add", "--kind", "tududi", "--name", "bob", "--set", "instance=1", "--yes")
        out = h.run("list").stderr
        self.assertIn("tududi", out)
        self.assertIn("instance 1  https://tui.example/api/mcp", out)
        self.assertRegex(out, r"alice\s+tududi-1-alice")
        self.assertRegex(out, r"bob\s+tududi-1-bob")
