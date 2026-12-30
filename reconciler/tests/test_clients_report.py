"""The clients report reads Hermes and Open WebUI and flags what is enabled but not listed (decision #104)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import clients_report as cr  # noqa: E402

TOOLS = """Built-in toolsets (cli):
  ✓ enabled  web  🔍 Web Search & Scraping
  ✗ disabled  video  🎬 Video Analysis
  ✓ enabled  terminal  💻 Terminal & Processes

Plugin toolsets (cli):
  ✓ enabled  tinyfish  🔌 Tinyfish

MCP servers:
  novak  all tools enabled
"""
MCP = """  MCP Servers:

  Name             Transport                      Tools        Status
  ──────────────── ────────────────────────────── ──────────── ──────────
  novak            http://gateway:8000/mcp        all          ✓ enabled
"""
PLUGINS = [{"name": "fal", "status": "enabled", "version": "1", "source": "bundled"},
           {"name": "mine", "status": "enabled", "version": "0.1", "source": "git"}]


def fake_run(args, **kw):
    cmd = " ".join(args)
    out = TOOLS if " tools list" in cmd else MCP if " mcp list" in cmd else json.dumps(PLUGINS)
    return SimpleNamespace(returncode=0, stdout=out, stderr="")


class FakeOwui:
    def report(self):
        return {"tools": [{"id": "t1", "name": "T", "enabled": True}],
                "functions": [{"id": "f1", "name": "F", "type": "filter", "enabled": False, "global": False}],
                "tool_servers": [{"id": "gw", "name": "Gateway", "enabled": True}]}


class ParseTests(unittest.TestCase):
    def test_toolsets_are_read_with_their_group_and_mcp_servers_left_out(self):
        rows = cr.parse_tools(TOOLS)
        self.assertEqual([(r["name"], r["enabled"], r["group"]) for r in rows],
                         [("web", True, "built-in"), ("video", False, "built-in"), ("terminal", True, "built-in"),
                          ("tinyfish", True, "plugin")])

    def test_mcp_servers_are_read(self):
        self.assertEqual(cr.parse_mcp(MCP), [{"name": "novak", "url": "http://gateway:8000/mcp", "tools": "all", "enabled": True}])


class ReportTests(unittest.TestCase):
    def hermes(self):
        return cr.Hermes("novak-hermes", fake_run)

    def test_nothing_is_flagged_without_an_expected_list(self):
        r = cr.collect({}, self.hermes(), FakeOwui(), now=lambda: 5)
        self.assertEqual((r["flagged"], r["hermes"]["checked"], r["openwebui"]["checked"]), (0, False, False))
        self.assertEqual(r["hermes"]["bundled_plugins"], {"enabled": 1, "total": 1})
        self.assertEqual([p["name"] for p in r["hermes"]["plugins"]], ["mine"])

    def test_what_is_enabled_and_not_listed_is_flagged_and_disabled_is_not(self):
        expected = {"hermes": {"platforms": ["cli"], "expected": {"toolsets": ["terminal"], "mcp": ["novak"]}},
                    "openwebui": {"expected": {"tool_servers": ["gw"]}}}
        r = cr.collect(expected, self.hermes(), FakeOwui(), now=lambda: 5)
        flags = {i["name"]: i["flag"] for i in r["hermes"]["platforms"]["cli"]}
        self.assertEqual(flags, {"web": "not listed", "video": "", "terminal": "", "tinyfish": "not listed"})
        self.assertEqual(r["hermes"]["plugins"][0]["flag"], "not listed")
        self.assertEqual(r["openwebui"]["tools"][0]["flag"], "not listed")
        self.assertEqual(r["openwebui"]["functions"][0]["flag"], "")          # off, so nothing to flag
        self.assertEqual(r["openwebui"]["tool_servers"][0]["flag"], "")
        self.assertEqual(r["flagged"], 4)

    def test_a_client_that_cannot_be_read_is_a_problem_not_a_crash(self):
        def failing(args, **kw):
            return SimpleNamespace(returncode=1, stdout="", stderr="no such container")
        r = cr.collect({}, cr.Hermes("x", failing), None, now=lambda: 1)
        self.assertNotIn("hermes", r)
        self.assertIn("hermes", r["problems"][0])

    def test_the_file_is_written_whole_and_readable(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            out = home / "status" / "clients.json"
            self.assertEqual(cr.main(["--out", str(out)], {"NOVAK_HOME": d}, fake_run), 0)
            self.assertIn("hermes", json.loads(out.read_text()))
            self.assertFalse(out.with_suffix(".tmp").exists())

    def test_an_expected_file_that_is_wrong_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "registry").mkdir()
            (Path(d) / "registry" / "clients.yaml").write_text("clients: [1, 2]\n")
            self.assertEqual(cr.main(["--stdout"], {"NOVAK_HOME": d}, fake_run), 2)


if __name__ == "__main__":
    unittest.main()
