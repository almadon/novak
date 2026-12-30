"""The host helper does only what its own list allows, and undoes a change that does not read back (decision #105)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import host_actions as ha  # noqa: E402

TOOLS_ON = "Built-in toolsets (cli):\n  ✓ enabled  web  Web\n  ✓ enabled  terminal  Terminal\n"
TOOLS_OFF = "Built-in toolsets (cli):\n  ✗ disabled  web  Web\n  ✓ enabled  terminal  Terminal\n"


class FakeHost(ha.Host):
    def __init__(self, tmp, readback_ok=True):
        super().__init__({"NOVAK_HOME": str(tmp)}, clock=lambda: 1000)
        self.data = Path(tmp) / "hermes"
        self.data.mkdir()
        (self.data / "config.yaml").write_text("original")
        self.calls, self.readback_ok, self.up = [], readback_ok, 0

    def hermes(self, *args, timeout=120):
        self.calls.append(args)
        if args[:2] == ("tools", "disable"):
            (self.data / "config.yaml").write_text("changed")
            return "ok"
        if args[:2] == ("tools", "list"):
            return TOOLS_OFF if self.readback_ok else TOOLS_ON
        return ""

    def novak_up(self):
        self.up += 1
        return "up done"

    def script(self, name, *args):
        self.scripts = getattr(self, "scripts", []) + [(name, *args)]
        return "ok"

    def report(self):
        return "report refreshed"


def request(rid="1000-abcdef01", action="client_toolset", params=None, at=1000):
    params = {"client": "hermes", "platform": "cli", "toolset": "web", "enabled": False} if params is None else params
    return {"id": rid, "action": action, "params": params, "person": "alice", "at": at}


class HostActionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)
        self.outbox = self.tmp / "outbox"
        self.outbox.mkdir()

    def drop(self, req):
        (self.outbox / f"{req['id']}.json").write_text(json.dumps(req))

    def result(self, rid="1000-abcdef01"):
        return json.loads((self.outbox / f"{rid}.result.json").read_text())

    def test_a_toolset_change_is_made_read_back_and_the_config_copied_first(self):
        host = FakeHost(self.tmp)
        self.drop(request())
        self.assertEqual(ha.run_once(host, self.outbox), 1)
        r = self.result()
        self.assertEqual(r["status"], "done")
        self.assertIn("web is now off", r["message"])
        self.assertTrue(list(host.data.glob("config.yaml.bak-konzol-*")))
        self.assertEqual((host.data / "config.yaml").read_text(), "changed")

    def test_a_change_that_does_not_read_back_is_undone(self):
        host = FakeHost(self.tmp, readback_ok=False)
        self.drop(request())
        ha.run_once(host, self.outbox)
        self.assertEqual(self.result()["status"], "failed")
        self.assertEqual((host.data / "config.yaml").read_text(), "original")

    def test_a_request_is_handled_once(self):
        host = FakeHost(self.tmp)
        self.drop(request(action="apply_registry", params={}))
        ha.run_once(host, self.outbox)
        ha.run_once(host, self.outbox)
        self.assertEqual(host.up, 1)

    def test_anything_off_the_list_or_malformed_is_refused_and_does_nothing(self):
        host = FakeHost(self.tmp)
        bad = [request("1000-abcdef02", "run_shell", {"cmd": "id"}),
               request("1000-abcdef03", params={"client": "hermes", "platform": "cli", "toolset": "web; rm -rf /", "enabled": False}),
               request("1000-abcdef04", params={"client": "hermes", "platform": "cli", "toolset": "web", "enabled": "no"}),
               request("1000-abcdef05", params={"client": "other", "platform": "cli", "toolset": "web", "enabled": True}),
               request("1000-abcdef06", "apply_registry", {"force": True}),
               request("1000-abcdef07", at=1000 - 7200)]
        for req in bad:
            self.drop(req)
        (self.outbox / "notes.json").write_text("not json")
        (self.outbox / "9-xx.json").write_text(json.dumps({"id": "other", "action": "apply_registry", "params": {}}))
        ha.run_once(host, self.outbox)
        for req in bad:
            self.assertEqual(self.result(req["id"])["status"], "failed", req["id"])
        self.assertEqual((host.calls, host.up), ([], 0))
        self.assertEqual((host.data / "config.yaml").read_text(), "original")

    def test_a_request_another_runner_has_claimed_is_left_alone(self):
        host = FakeHost(self.tmp)
        req = request(action="apply_registry", params={})
        self.drop(req)
        (self.outbox / f"{req['id']}.claim").write_text("")
        self.assertEqual(ha.run_once(host, self.outbox), 0)
        self.assertEqual(host.up, 0)

    def test_a_key_is_revoked_and_access_changed_through_the_fixed_scripts(self):
        host = FakeHost(self.tmp)
        self.drop(request("1000-abcdef10", "revoke_key", {"id": "k-0a1b2c3d"}))
        self.drop(request("1000-abcdef11", "entry_access", {"who": "alice", "entry": "outline-1-alice", "grant": False}))
        self.drop(request("1000-abcdef12", "entry_access", {"who": "alice", "entry": "x", "grant": True}))
        ha.run_once(host, self.outbox)
        self.assertEqual(host.scripts, [("keys.py", "revoke", "k-0a1b2c3d"), ("people.py", "detach", "alice", "outline-1-alice"),
                                        ("people.py", "attach", "alice", "x")])

    def test_bad_key_ids_and_names_never_reach_a_script(self):
        host = FakeHost(self.tmp)
        bad = [request("1000-abcdef20", "revoke_key", {"id": "k-1; rm -rf /"}),
               request("1000-abcdef21", "revoke_key", {"id": "k-0a1b2c3d", "x": 1}),
               request("1000-abcdef22", "entry_access", {"who": "../etc", "entry": "x", "grant": True}),
               request("1000-abcdef23", "entry_access", {"who": "alice", "entry": "x", "grant": "yes"})]
        for r in bad:
            self.drop(r)
        ha.run_once(host, self.outbox)
        self.assertFalse(hasattr(host, "scripts"))
        for r in bad:
            self.assertEqual(self.result(r["id"])["status"], "failed")

    def test_the_report_refresh_needs_no_parameters(self):
        host = FakeHost(self.tmp)
        self.drop(request(action="clients_report", params={}))
        ha.run_once(host, self.outbox)
        self.assertEqual(self.result()["message"], "report refreshed")


if __name__ == "__main__":
    unittest.main()
