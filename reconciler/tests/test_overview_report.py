"""The overview copies only a few fields of each container and only this project's (decision #108)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import overview_report as o  # noqa: E402

PS = "\n".join(json.dumps(r) for r in [
    {"Names": "novak-gateway", "State": "running", "Status": "Up 2 hours (healthy)", "Image": "ghcr.io/x/novak-gateway@sha256:abc",
     "Labels": "secret=1", "Ports": "100.1.2.3:1->2", "Mounts": "/etc/secret"},
    {"Names": "novak-hermes", "State": "exited", "Status": "Exited (1) 3 minutes ago", "Image": "hermes:1.0.8"},
    {"Names": "other-thing", "State": "running", "Status": "Up", "Image": "x"},
    {"Names": "novak-bad name", "State": "running", "Status": "Up", "Image": "x"},
]) + "\nnot json\n"


class OverviewTests(unittest.TestCase):
    def test_only_this_project_and_only_a_few_fields(self):
        rows = o.parse_ps(PS, "novak")
        self.assertEqual([r["name"] for r in rows], ["gateway", "hermes"])
        self.assertEqual(rows[0], {"name": "gateway", "state": "running", "health": "healthy", "up": "Up 2 hours (healthy)", "image": "novak-gateway"})
        text = json.dumps(rows)
        for leak in ("secret", "100.1.2.3", "Mounts", "sha256"):
            self.assertNotIn(leak, text)

    def test_storage_reports_sizes_and_the_mount_name_only(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "hermes").mkdir()
            rows = o.storage({"HERMES_DATA_DIR": str(Path(d) / "hermes"), "KEYHOLE_DATA_DIR": str(Path(d) / "missing")}, Path(d))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["holds"], ["novak", "hermes"])
        self.assertGreater(rows[0]["total"], rows[0]["used"] - 1)
        self.assertNotIn("/", rows[0]["disk"])
        self.assertNotIn(d, json.dumps(rows))

    def test_engine_names_the_model_it_was_started_with_and_nothing_else(self):
        up = [{"name": "keyhole-engine", "state": "running", "health": "healthy", "up": "Up 2 hours", "image": "keyhole"}]
        self.assertEqual(o.engine({"KEYHOLE_MODEL": "qwen4-35b-q4km", "KEYHOLE_CTX": "32768", "KEYHOLE_LAN_KEY": "x"}, up),
                         {"name": "Keyhole", "state": "running", "health": "healthy", "up": "Up 2 hours", "model": "qwen4-35b-q4km", "ctx": 32768})
        d = o.engine({"KEYHOLE_MODEL": "", "KEYHOLE_CTX": ""}, up)          # unset in .env: the compose defaults
        self.assertEqual((d["model"], d["ctx"]), ("qwen4-35b-q4km", 65536))
        odd = o.engine({"KEYHOLE_MODEL": "a b; id", "KEYHOLE_CTX": "lots"}, up)
        self.assertEqual((odd["model"], odd["ctx"]), ("", None))
        self.assertEqual(o.engine({}, [{"name": "ollama", "state": "exited", "health": "", "up": "", "image": "ollama"}]),
                         {"name": "Ollama", "state": "exited", "health": "", "up": ""})
        self.assertIsNone(o.engine({}, [{"name": "gateway", "state": "running", "health": "", "up": "", "image": "g"}]))

    def test_not_ok_lists_stopped_and_unhealthy(self):
        run = lambda *a, **k: SimpleNamespace(returncode=0, stdout=PS)
        r = o.collect({}, run, clock=lambda: 5)
        self.assertEqual((r["not_ok"], r["at"]), (["hermes"], 5))

    def test_drift_names_only(self):
        tmp = Path(tempfile.mkdtemp())
        repo, home = tmp / "repo", tmp / "home"
        (repo / "registry").mkdir(parents=True)
        (home / "registry").mkdir(parents=True)
        (repo / ".env.example").write_text("A=1\nB=2\nNEW_ONE=3\nSECRET_X=set-in-keychain\n# C=4\n")
        (home / ".env").write_text("A=hunter2\nB=2\nOLD_ONE=9\nC=5\n")
        (home / "secrets.env").write_text("SECRET_X=topsecret\n")
        (repo / "registry" / "mcp-servers.yaml").write_text("servers:\n  - name: outline\n  - name: brave\n")
        (home / "registry" / "mcp-servers.yaml").write_text("servers:\n  - name: outline\n  - name: old-thing\n")
        d = o.drift(repo, home)
        self.assertEqual((d["settings_added"], d["settings_gone"]), (["NEW_ONE"], ["OLD_ONE"]))
        self.assertEqual((d["servers_added"], d["servers_gone"]), (["brave"], ["old-thing"]))
        self.assertNotIn("hunter2", json.dumps(d))
        self.assertNotIn("topsecret", json.dumps(d))
        self.assertFalse(o.drift(repo, tmp / "none")["checked"])

    def test_persona_warnings_are_counted_from_the_router_log(self):
        run = lambda *a, **k: SimpleNamespace(returncode=0, stdout="x PERSONA_DRIFT a\nPERSONA_DRIFT b", stderr="")
        self.assertEqual(o.persona_drift("novak", run), 2)
        self.assertIsNone(o.persona_drift("novak", lambda *a, **k: SimpleNamespace(returncode=1, stdout="", stderr="")))

    def test_a_docker_failure_is_said_not_hidden(self):
        r = o.collect({}, lambda *a, **k: SimpleNamespace(returncode=1, stdout=""))
        self.assertEqual((r["services"], r["problems"]), ([], ["docker ps failed"]))
        def boom(*a, **k): raise OSError("no docker")
        self.assertEqual(o.collect({}, boom)["problems"], ["docker ps did not run"])

    def test_written_atomically_where_the_gateway_reads_it(self):
        home = Path(tempfile.mkdtemp())
        path = o.write({"at": 1}, home)
        self.assertEqual(path, home / "status" / "overview.json")
        self.assertEqual(json.loads(path.read_text()), {"at": 1})


if __name__ == "__main__":
    unittest.main()
