"""The tool connections Open WebUI loads when it starts (decision #88)."""
import json
import stat
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "reconciler"))
import owui_apply  # noqa: E402

ENV = {"OWUI_GATEWAY_KEY": "gateway-key-yyyyyyyy"}
CONFIG = owui_apply.load_config(REPO / "registry" / "openwebui.yaml")
UP = (REPO / "scripts" / "up.sh").read_text()


def connections(text: str) -> list:
    name, _, value = text.rstrip("\n").partition("=")
    assert name == "TOOL_SERVER_CONNECTIONS" and value[0] == value[-1] == "'", text[:80]
    assert "'" not in value[1:-1] and "\n" not in value, "compose would cut the value short"
    return json.loads(value[1:-1])


class StartupEnvTests(unittest.TestCase):
    def test_every_connection_in_the_repository_file_is_there_as_the_api_would_set_it(self):
        got = connections(owui_apply.startup_env(CONFIG, ENV))
        self.assertEqual(got, [owui_apply.want_connection(s, None, ENV) for s in CONFIG["tool_servers"]])
        main = next(c for c in got if c["info"]["id"] == "novak-gateway")
        self.assertEqual(main["key"], ENV["OWUI_GATEWAY_KEY"])
        self.assertIsInstance(main["headers"], dict)               # Open WebUI ignores headers given as text
        self.assertEqual(main["headers"]["X-Novak-Chat"], "{{CHAT_ID}}")
        self.assertEqual(main["config"], {"enable": True})

    def test_an_apostrophe_survives(self):
        cfg = {"tool_servers": [{"id": "a", "name": "A person's $tools", "url": "http://x/mcp"}], "models": []}
        self.assertEqual(connections(owui_apply.startup_env(cfg, ENV))[0]["info"]["name"], "A person's $tools")

    def test_with_no_key_yet_nothing_is_offered(self):
        for env in ({}, {"OWUI_GATEWAY_KEY": "set-in-keychain"}):
            self.assertEqual(owui_apply.startup_env(CONFIG, env), "")

    def test_the_file_is_private_and_says_when_it_changed(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "owui.env"
            self.assertTrue(owui_apply.write_startup_env(CONFIG, ENV, target))
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            target.chmod(0o666)
            self.assertFalse(owui_apply.write_startup_env(CONFIG, ENV, target))
            self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
            self.assertTrue(owui_apply.write_startup_env(CONFIG, {"OWUI_GATEWAY_KEY": "another"}, target))
            self.assertEqual(list(Path(d).iterdir()), [target])

    def test_the_command_needs_no_admin_key_and_prints_no_key(self):
        with tempfile.TemporaryDirectory() as d:
            said = []
            rc = owui_apply.main(["--file", str(REPO / "registry" / "openwebui.yaml"),
                                  "--startup-env", str(Path(d) / "owui.env")], env=ENV, out=said.append)
            self.assertEqual((rc, said), (0, ["changed"]))


class WiringTests(unittest.TestCase):
    def test_compose_gives_the_file_to_open_webui(self):
        services = yaml.safe_load((REPO / "docker-compose.yml").read_text())["services"]
        self.assertIn({"path": "./owui.env", "required": False}, services["open-webui"]["env_file"])

    def test_up_writes_it_from_the_synced_file_before_containers_start(self):
        order = [UP.index(x) for x in ("registry_sync.py\" sync", "--startup-env", "reconciler/reconcile.py\"",
                                       "owui_apply.py\" --apply")]
        self.assertEqual(order, sorted(order))
        self.assertEqual(UP.count("registry_sync.py\" sync"), 1)


if __name__ == "__main__":
    unittest.main()
