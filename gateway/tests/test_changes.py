import json
import os
import time
import unittest
import urllib.error
import urllib.request

import yaml

from novak_gateway.directory import sha256

from test_gateway import World

ADMIN, CHANGE = "admin-key-eeeeeeeeeeee", "change-key-ffffffffffff"
MID = "0a1b2c3d-0000-4000-8000-000000000001"


def world(test, timeout=5):
    w = World(test, confirm_timeout=timeout,
              settings={"admin": {"key_sha256": sha256(ADMIN), "change_key_sha256": sha256(CHANGE)}})
    # Give alice the conventionally named memory entry, pointing at the fake backend.
    servers = yaml.safe_load((w.dir / "mcp-servers.yaml").read_text())["servers"]
    srv = next(s for s in servers if s["name"] == "hs-alice")
    servers.append({**srv, "name": "hindsight-alice"})
    (w.dir / "mcp-servers.yaml").write_text(yaml.safe_dump({"servers": servers}))
    people = yaml.safe_load((w.dir / "people.yaml").read_text())
    people["people"]["alice"]["entries"].append("hindsight-alice")
    (w.dir / "people.yaml").write_text(yaml.safe_dump(people))
    time.sleep(0.05)
    return w


def post(w, body, key=CHANGE):
    req = urllib.request.Request(w.base + "/admin/changes", data=json.dumps(body).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {key}"} if key else {})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def until(fn, seconds=4):
    end = time.time() + seconds
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.05)
    return None


def calls(w):
    return [p for m, a, p in w.seen["hs-alice"] if m == "tools/call" and p["name"] == "invalidate_memory"]


ASK = {"person": "alice", "action": "forget_memory", "bank": "alice", "memory_id": MID}


class ChangeTests(unittest.TestCase):
    def test_only_the_change_key_opens_it(self):
        w = world(self)
        for k in (None, ADMIN, w.keys["alice"], w.keys["owui"]):
            self.assertEqual(post(w, ASK, k)[0], 401, k)
        self.assertEqual(w.approvals.listing()["pending"], [])

    def test_the_status_key_cannot_ask_and_the_change_key_cannot_read_status(self):
        w = world(self)
        req = urllib.request.Request(w.base + "/admin/today", headers={"Authorization": f"Bearer {CHANGE}"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req)
        self.assertEqual(cm.exception.code, 401)

    def test_nothing_happens_until_the_person_says_yes(self):
        w = world(self)
        self.assertEqual(post(w, ASK), (202, {"status": "asked"}))
        pending = until(lambda: w.approvals.listing()["pending"])
        self.assertTrue(pending)
        self.assertEqual((pending[0]["person"], pending[0]["tool"]), ("alice", "invalidate_memory"))
        self.assertEqual(calls(w), [])                         # asked, not done
        self.assertTrue(until(lambda: w.notes))                # and their phone was told
        w.approvals.decide(pending[0]["id"], True)
        done = until(lambda: calls(w))
        self.assertEqual(done[0]["arguments"]["memory_id"], MID)
        row = until(lambda: [r for r in w.audit.recent("alice") if r["decision"] == "approved"])
        self.assertEqual((row[0]["via"], row[0]["entry"]), ("console", "hindsight-alice"))

    def test_a_no_changes_nothing(self):
        w = world(self)
        post(w, ASK)
        pending = until(lambda: w.approvals.listing()["pending"])
        w.approvals.decide(pending[0]["id"], False)
        self.assertTrue(until(lambda: [r for r in w.audit.recent("alice") if r["decision"] == "denied"]))
        self.assertEqual(calls(w), [])

    def test_silence_expires_and_changes_nothing(self):
        w = world(self, timeout=0.3)
        post(w, ASK)
        self.assertTrue(until(lambda: [r for r in w.audit.recent("alice") if r["decision"] == "expired"]))
        self.assertEqual(calls(w), [])

    def test_only_a_persons_own_banks_and_ids_of_the_right_shape(self):
        w = world(self)
        self.assertEqual(post(w, {**ASK, "bank": "bob"})[0], 403)
        self.assertEqual(post(w, {**ASK, "bank": "household"})[0], 403)
        self.assertEqual(post(w, {**ASK, "bank": "../x"})[0], 403)
        self.assertEqual(post(w, {**ASK, "memory_id": "x; drop"})[0], 400)
        self.assertEqual(post(w, {**ASK, "action": "delete_everything"})[0], 400)
        self.assertEqual(post(w, {**ASK, "person": "nobody"})[0], 404)
        self.assertEqual(post(w, {**ASK, "person": "bob"})[0], 403)    # bob has no alice bank
        self.assertEqual(w.approvals.listing()["pending"], [])

    def test_a_flood_is_stopped_at_three_waiting(self):
        w = world(self, timeout=30)
        codes = []
        for i in range(5):
            codes.append(post(w, {**ASK, "memory_id": f"0a1b2c3d-0000-4000-8000-00000000000{i}"})[0])
            until(lambda: len(w.approvals.listing()["pending"]) >= min(i + 1, 3), 2)
        self.assertEqual(codes, [202, 202, 202, 429, 429])
        for p in w.approvals.listing()["pending"]:                # let the waiting threads finish
            w.approvals.decide(p["id"], False)
        until(lambda: len([r for r in w.audit.recent("alice") if r["decision"] == "denied"]) >= 3, 3)


if __name__ == "__main__":
    unittest.main()


class HostActionTests(unittest.TestCase):
    """Things for the host to do (decision #105): held for a yes, written to the outbox only after it."""

    def setUp(self):
        import os
        import tempfile
        self.out = tempfile.mkdtemp()
        os.environ["GATEWAY_OUTBOX"] = self.out
        self.addCleanup(os.environ.pop, "GATEWAY_OUTBOX", None)
        self.addCleanup(__import__("shutil").rmtree, self.out, True)

    def world(self, people=("alice",)):
        w = World(self, confirm_timeout=5, settings={"admin": {
            "key_sha256": sha256(ADMIN), "change_key_sha256": sha256(CHANGE), "host_actions": {"people": list(people)}}})
        return w

    def files(self):
        import os
        return sorted(f for f in os.listdir(self.out) if f.endswith(".json"))

    TOGGLE = {"person": "alice", "action": "client_toolset", "client": "hermes", "platform": "cli",
              "toolset": "web", "enabled": False}

    def test_nothing_is_written_until_the_person_says_yes(self):
        w = self.world()
        self.assertEqual(post(w, self.TOGGLE), (202, {"status": "asked"}))
        pending = until(lambda: w.approvals.listing()["pending"])
        self.assertEqual((pending[0]["entry"], pending[0]["tool"]), ("host", "client_toolset"))
        self.assertEqual(self.files(), [])
        w.approvals.decide(pending[0]["id"], True)
        self.assertTrue(until(self.files))
        req = json.loads(open(f"{self.out}/{self.files()[0]}").read())
        self.assertEqual((req["action"], req["params"]["toolset"], req["person"]), ("client_toolset", "web", "alice"))
        row = until(lambda: [r for r in w.audit.recent("alice") if r["decision"] == "approved"])
        self.assertEqual(row[0]["entry"], "host")

    def test_a_no_writes_nothing(self):
        w = self.world()
        post(w, self.TOGGLE)
        pending = until(lambda: w.approvals.listing()["pending"])
        w.approvals.decide(pending[0]["id"], False)
        self.assertTrue(until(lambda: [r for r in w.audit.recent("alice") if r["decision"] == "denied"]))
        self.assertEqual(self.files(), [])

    def test_only_listed_people_and_only_checked_parameters(self):
        w = self.world(people=("alice",))
        self.assertEqual(post(w, {**self.TOGGLE, "person": "bob"})[0], 403)
        self.assertEqual(post(w, {**self.TOGGLE, "toolset": "web; id"})[0], 400)
        self.assertEqual(post(w, {**self.TOGGLE, "client": "owui"})[0], 400)
        self.assertEqual(post(w, {**self.TOGGLE, "enabled": "false"})[0], 400)
        self.assertEqual(w.approvals.listing()["pending"], [])
        off = self.world(people=())
        self.assertEqual(post(off, self.TOGGLE)[0], 403)

    def test_access_changes_name_real_people_entries_and_keys(self):
        w = self.world()
        ok = {"person": "alice", "action": "entry_access", "who": "alice", "entry": "hs-alice", "grant": False}
        self.assertEqual(post(w, ok)[0], 202)
        pending = until(lambda: w.approvals.listing()["pending"])
        self.assertEqual(pending[0]["tool"], "entry_access")
        w.approvals.decide(pending[0]["id"], False)
        for bad in ({**ok, "entry": "nope"}, {**ok, "who": "nobody"}, {**ok, "grant": True},   # alice already has it
                    {"person": "alice", "action": "revoke_key", "id": "k-00000000"},
                    {"person": "alice", "action": "revoke_key", "id": "k-1; id"}):
            self.assertEqual(post(w, bad)[0], 400, bad)

    def test_a_new_entry_is_checked_against_the_people_and_entries_it_touches(self):
        w = self.world()
        servers = yaml.safe_load((w.dir / "mcp-servers.yaml").read_text())["servers"]
        next(x for x in servers if x["name"] == "hs-alice").update(service="tududi", instance=1)
        (w.dir / "mcp-servers.yaml").write_text(yaml.safe_dump({"servers": servers}))
        time.sleep(0.05)
        acct = {"person": "alice", "action": "add_entry", "kind": "tududi", "user": "bob", "instance": "1"}
        self.assertEqual(post(w, acct)[0], 202)                      # a server the registry knows: no address needed
        pending = until(lambda: w.approvals.listing()["pending"])
        self.assertEqual(pending[0]["tool"], "add_entry")
        w.approvals.decide(pending[0]["id"], False)
        new = {**acct, "instance": "2"}
        for bad in ({**new},                                               # a new server needs its address
                    {**new, "url": "file:///etc/passwd"}, {**new, "url": "https://a b"},
                    {**acct, "user": "nobody"}, {**acct, "kind": "vikunja"}, {**acct, "instance": "1; id"},
                    {**acct, "user": "alice", "instance": "1", "kind": "tududi", "x": 1},
                    {**new, "url": "https://tasks.example.com/mcp", "org": "a\x07b"},
                    {"person": "alice", "action": "add_entry", "kind": "hindsight", "bank": "Bob"},
                    {"person": "alice", "action": "add_entry", "kind": "hindsight", "bank": "bob", "voice_safe": "no"}):
            self.assertEqual(post(w, bad)[0], 400, bad)
        self.assertEqual(post(w, {**new, "url": "https://tasks.example.com/api/mcp", "org": "acme"})[0], 202)
        until(lambda: w.approvals.listing()["pending"])
        self.assertEqual(post(w, {"person": "alice", "action": "add_entry", "kind": "hindsight", "bank": "carol"})[0], 202)

    def test_a_switch_names_a_real_entry_and_is_refused_while_someone_has_it(self):
        w = self.world()
        servers = yaml.safe_load((w.dir / "mcp-servers.yaml").read_text())["servers"]
        servers.append({"name": "spare", "kind": "external", "url": "http://x.invalid/mcp", "enabled": False})
        (w.dir / "mcp-servers.yaml").write_text(yaml.safe_dump({"servers": servers}))
        time.sleep(0.05)
        os.utime(w.dir / "mcp-servers.yaml", (time.time() + 5, time.time() + 5))
        ask = {"person": "alice", "action": "entry_enabled", "entry": "spare", "enabled": True}
        self.assertEqual(post(w, ask)[0], 202)                       # a disabled entry can be switched on
        pending = until(lambda: w.approvals.listing()["pending"])
        self.assertEqual(pending[0]["tool"], "entry_enabled")
        w.approvals.decide(pending[0]["id"], False)
        for bad in ({**ask, "enabled": False},                       # already off
                    {**ask, "entry": "nope"}, {**ask, "entry": "spare; id"}, {**ask, "enabled": "true"}, {**ask, "x": 1},
                    {**ask, "entry": "hs-alice", "enabled": True}):  # already on
            self.assertEqual(post(w, bad)[0], 400, bad)
        code, body = post(w, {**ask, "entry": "hs-alice", "enabled": False})
        self.assertEqual(code, 409)                                   # alice still has it
        self.assertIn("take it away first", body["error"])

    def test_a_refresh_only_reads_so_it_asks_nobody(self):
        w = self.world()
        self.assertEqual(post(w, {"person": "alice", "action": "clients_report"})[0], 202)
        self.assertTrue(until(self.files))
        self.assertEqual(w.approvals.listing()["pending"], [])

    def test_the_admin_key_lists_what_was_asked_and_how_it_went(self):
        w = self.world()
        post(w, {"person": "alice", "action": "clients_report"})
        until(self.files)
        import urllib.request
        def get(key):
            req = urllib.request.Request(w.base + "/admin/actions", headers={"Authorization": f"Bearer {key}"})
            return urllib.request.urlopen(req)
        listing = json.loads(get(ADMIN).read())["actions"]
        self.assertEqual((listing[0]["action"], listing[0]["status"]), ("clients_report", "waiting for the host"))
        with self.assertRaises(urllib.error.HTTPError) as cm:
            get(CHANGE)
        self.assertEqual(cm.exception.code, 401)


class AdminToolsTests(unittest.TestCase):
    """The tools overview (decision #106): who has each entry, which roles reach it, how it was used. No addresses."""

    def get(self, w, key):
        req = urllib.request.Request(w.base + "/admin/tools", headers={"Authorization": f"Bearer {key}"})
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())

    def test_lists_entries_with_people_roles_and_use_but_no_addresses(self):
        w = world(self)
        data = self.get(w, ADMIN)
        row = next(e for e in data["entries"] if e["name"] == "hindsight-alice")
        self.assertIn("alice", row["people"])
        self.assertIn("personal", row["roles"])
        self.assertEqual((row["calls"], row["last"]), (0, None))
        self.assertNotIn("url", json.dumps(data).lower())
        w.audit.record(type("I", (), {"name": "alice", "via": "t"})(), "hindsight-alice", "x", "read", "allowed", "ok")
        row = next(e for e in self.get(w, ADMIN)["entries"] if e["name"] == "hindsight-alice")
        self.assertEqual(row["calls"], 1)

    def test_carries_the_instance_name_when_the_registry_has_one(self):
        w = world(self)
        servers = yaml.safe_load((w.dir / "mcp-servers.yaml").read_text())["servers"]
        next(x for x in servers if x["name"] == "hindsight-alice").update(instance_name="Family memory", org="acme", service="hindsight", instance=1)
        (w.dir / "mcp-servers.yaml").write_text(yaml.safe_dump({"servers": servers}))
        time.sleep(0.05)
        rows = {e["name"]: e for e in self.get(w, ADMIN)["entries"]}
        self.assertEqual(rows["hindsight-alice"]["instance_name"], "Family memory")
        self.assertEqual(rows["hs-alice"]["instance_name"], "")
        self.assertEqual((rows["hindsight-alice"]["org"], rows["hs-alice"]["org"]), ("acme", ""))
        self.assertEqual((rows["hindsight-alice"]["service"], rows["hindsight-alice"]["instance"], rows["hs-alice"]["instance"]), ("hindsight", "1", ""))

    def test_lists_entries_that_are_switched_off_by_name_only(self):
        w = world(self)
        servers = yaml.safe_load((w.dir / "mcp-servers.yaml").read_text())["servers"]
        servers.append({"name": "spare", "kind": "external", "url": "http://private.invalid/x", "auth": "SPARE_TOKEN", "enabled": False,
                        "service": "tududi", "instance": 3, "instance_name": "Spare", "org": "acme", "user": "alice"})
        (w.dir / "mcp-servers.yaml").write_text(yaml.safe_dump({"servers": servers}))
        import os
        os.utime(w.dir / "mcp-servers.yaml", (time.time() + 5, time.time() + 5))
        data = self.get(w, ADMIN)
        self.assertEqual(data["disabled"], [{"name": "spare", "kind": "external", "service": "tududi", "instance": "3",
                                             "instance_name": "Spare", "org": "acme", "user": "alice"}])
        self.assertNotIn("private.invalid", json.dumps(data))
        self.assertNotIn("SPARE_TOKEN", json.dumps(data))
        self.assertNotIn("spare", [e["name"] for e in data["entries"]])

    def test_needs_the_admin_key(self):
        w = world(self)
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.get(w, CHANGE)
        self.assertEqual(cm.exception.code, 401)


class AdminAccessTests(unittest.TestCase):
    """The access overview (decision #107): people, key ids and roles. No keys, hashes, emails or addresses."""

    def get(self, w, key):
        req = urllib.request.Request(w.base + "/admin/access", headers={"Authorization": f"Bearer {key}"})
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())

    def test_lists_people_and_roles_without_secrets(self):
        w = world(self)
        data = self.get(w, ADMIN)
        alice = next(p for p in data["people"] if p["name"] == "alice")
        self.assertIn("hindsight-alice", alice["entries"])
        self.assertIn("personal", [r["name"] for r in data["roles"]])
        text = json.dumps(data).lower()
        for leak in ("sha256", "@", "url", "http"):
            self.assertNotIn(leak, text)

    def test_needs_the_admin_key(self):
        w = world(self)
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.get(w, CHANGE)
        self.assertEqual(cm.exception.code, 401)


class AdminOverviewTests(unittest.TestCase):
    """The overview (decision #108): the host's report passed on, plus what the gateway itself sees."""

    def get(self, w, key):
        req = urllib.request.Request(w.base + "/admin/overview", headers={"Authorization": f"Bearer {key}"})
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())

    def test_without_a_host_report_the_gateway_part_still_answers(self):
        import os, tempfile
        os.environ["GATEWAY_STATUS_DIR"] = tempfile.mkdtemp()
        self.addCleanup(os.environ.pop, "GATEWAY_STATUS_DIR", None)
        data = self.get(world(self), ADMIN)
        self.assertIsNone(data["host"])
        self.assertEqual(data["gateway"]["pending_approvals"], 0)
        self.assertGreater(data["gateway"]["people"], 0)

    def test_passes_on_the_host_report_and_needs_the_admin_key(self):
        import os, tempfile
        d = tempfile.mkdtemp()
        open(f"{d}/overview.json", "w").write(json.dumps({"services": [{"name": "gateway"}]}))
        os.environ["GATEWAY_STATUS_DIR"] = d
        self.addCleanup(os.environ.pop, "GATEWAY_STATUS_DIR", None)
        w = world(self)
        self.assertEqual(self.get(w, ADMIN)["host"]["services"][0]["name"], "gateway")
        with self.assertRaises(urllib.error.HTTPError) as cm:
            self.get(w, CHANGE)
        self.assertEqual(cm.exception.code, 401)
