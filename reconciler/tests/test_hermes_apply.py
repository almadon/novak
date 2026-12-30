import json
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hermes_apply as ha  # noqa: E402

LIVE = """\
# a comment Hermes wrote
providers:
  spire:
    base_url: http://old:8000/v1
    models:
      a/b: {}
mcp_servers:
  novak:
    url: http://gateway:8000/mcp
    timeout: 300
terminal:
  backend: local
"""

FILE = """\
hermes:
  profiles:
    default:
      config:
        providers.spire.base_url: "http://${HOSTALIAS:-keyhole}:8000/v1"
        providers.spire.models: {a/b: {}, c/d: {}}
        mcp_servers.novak.timeout: 300
        mcp_servers.novak.headers: {Authorization: "Bearer $${NOVAK_GATEWAY_KEY}"}
      files:
        hindsight/config.json: {api_url: "http://memory-proxy:8000", auto_recall: true}
      env_required: [NOVAK_GATEWAY_KEY]
"""


def nested_set(cfg, key, value):
    node = cfg
    parts = key.split(".")
    for p in parts[:-1]:
        node = node.setdefault(p, {})
    node[parts[-1]] = value


class FakeHermes(ha.Hermes):
    """Hermes' own `config set`, done on the file; restarts are counted."""

    def __init__(self, data_dir):
        super().__init__("novak-hermes", data_dir)
        self.restarts, self.fail_set_at, self.fail_check, self.fail_restart_times = 0, None, False, 0
        self.sets = 0
        self.drop_writes = False

    def set(self, profile, key, value):
        self.sets += 1
        if self.fail_set_at == self.sets:
            raise ha.ApplyError("boom")
        if self.drop_writes:
            return ""
        path = self.home(profile) / "config.yaml"
        cfg = yaml.safe_load(path.read_text())
        # as `hermes config set` does: a string is text, anything else arrives as JSON
        nested_set(cfg, key, value)
        path.write_text(yaml.safe_dump(cfg))
        return "ok"

    def check(self, profile):
        if self.fail_check:
            raise ha.ApplyError("hermes config check failed: bad")
        return ""

    def restart(self):
        self.restarts += 1

    def wait_ready(self, seconds=120):
        if self.fail_restart_times and self.restarts <= self.fail_restart_times:
            raise ha.ApplyError("did not come back up")


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.data = self.root / "data"
        (self.data / "hindsight").mkdir(parents=True)
        (self.data / "config.yaml").write_text(LIVE)
        (self.data / "hindsight" / "config.json").write_text(json.dumps({"api_url": "http://old", "bank_id": "tmeuze"}))
        (self.data / ".env").write_text("NOVAK_GATEWAY_KEY=abc\nHINDSIGHT_API_KEY=\n# C=1\n")
        self.reg = self.root / "hermes.yaml"
        self.reg.write_text(FILE)
        self.env = {"NOVAK_HOME": str(self.root)}
        self.lines = []
        self.h = FakeHermes(self.data)

    def out(self, *a):
        self.lines.append(" ".join(str(x) for x in a))

    def cfg(self):
        return ha.load_config(self.reg)

    def live(self):
        return yaml.safe_load((self.data / "config.yaml").read_text())

    def jfile(self):
        return json.loads((self.data / "hindsight" / "config.json").read_text())


class LoadTests(Base):
    def bad(self, text, fragment):
        self.reg.write_text(text)
        with self.assertRaises(ha.ConfigError) as cm:
            self.cfg()
        self.assertIn(fragment, str(cm.exception))

    def test_a_good_file_loads(self):
        self.assertEqual(list(self.cfg()["profiles"]), ["default"])

    def test_a_missing_file_says_how_to_make_it(self):
        self.reg.unlink()
        with self.assertRaises(ha.ConfigError) as cm:
            self.cfg()
        self.assertIn("hermes init", str(cm.exception))

    def test_a_secret_written_into_the_file_is_refused(self):
        self.bad("hermes:\n  profiles:\n    default:\n      config:\n        a.api_key: sk-12345\n", "secret")
        self.bad("hermes:\n  profiles:\n    default:\n      config:\n        a.token: \"${SOME}\"\n", "secret")

    def test_a_reference_hermes_fills_in_is_fine(self):
        self.reg.write_text("hermes:\n  profiles:\n    default:\n      config:\n        a.api_key: \"$${KEY}\"\n")
        self.cfg()

    def test_text_that_would_be_read_as_a_number_is_refused(self):
        self.bad("hermes:\n  profiles:\n    default:\n      config:\n        a.b: \"301\"\n", "not plain text")
        self.bad("hermes:\n  profiles:\n    default:\n      config:\n        a.b: \"true\"\n", "not plain text")

    def test_bad_key_names_paths_and_values_are_refused(self):
        self.bad("hermes:\n  profiles:\n    default:\n      config:\n        'a b': x\n", "dotted path")
        self.bad("hermes:\n  profiles:\n    default:\n      config:\n        a.b: null\n", "no value")
        self.bad("hermes:\n  profiles:\n    default:\n      files:\n        ../x.json: {a: 1}\n", "inside Hermes")
        self.bad("hermes:\n  profiles:\n    Bad Name:\n      config: {a.b: x}\n", "profile name")
        self.bad("hermes:\n  restart: sometimes\n  profiles:\n    default: {}\n", "restart")
        self.bad("hermes: {}\n", "profiles")


class ExpandTests(unittest.TestCase):
    def test_variables_defaults_and_the_escape(self):
        env = {"A": "alpha"}
        self.assertEqual(ha.expand("x-${A}-${B:-beta}", env), "x-alpha-beta")
        self.assertEqual(ha.expand("Bearer $${KEY}", env), "Bearer ${KEY}")
        self.assertEqual(ha.expand({"k": ["${A}"]}, env), {"k": ["alpha"]})
        self.assertEqual(ha.expand(5, env), 5)

    def test_an_unset_variable_without_default_is_an_error(self):
        with self.assertRaises(ha.ConfigError):
            ha.expand("${NOPE}", {})


class DriftTests(Base):
    def test_reports_what_differs_and_changes_nothing(self):
        before = (self.data / "config.yaml").read_text()
        n = ha.run(self.cfg(), self.h, self.env, False, self.out)
        text = "\n".join(self.lines)
        self.assertEqual(n, 5)   # base_url, models, headers, api_url, auto_recall
        self.assertIn("providers.spire.base_url: http://old:8000/v1 -> http://keyhole:8000/v1", text)
        self.assertIn("mcp_servers.novak.headers: (not set)", text)
        self.assertIn("hindsight/config.json: api_url", text)
        self.assertIn("auto_recall", text)
        self.assertEqual((self.data / "config.yaml").read_text(), before)
        self.assertEqual(self.h.restarts, 0)

    def test_an_unset_secret_name_is_reported_not_guessed(self):
        (self.data / ".env").write_text("OTHER=1\n")
        ha.run(self.cfg(), self.h, self.env, False, self.out)
        self.assertIn("NOVAK_GATEWAY_KEY is not set in Hermes' .env", "\n".join(self.lines))

    def test_an_empty_value_counts_as_not_set(self):
        (self.data / ".env").write_text("NOVAK_GATEWAY_KEY=\n")
        ha.run(self.cfg(), self.h, self.env, False, self.out)
        self.assertIn("NOVAK_GATEWAY_KEY is not set", "\n".join(self.lines))


class ApplyTests(Base):
    def apply(self):
        return ha.run(self.cfg(), self.h, self.env, True, self.out)

    def test_apply_makes_it_match_restarts_once_and_keeps_a_copy(self):
        self.apply()
        cfg = self.live()
        self.assertEqual(cfg["providers"]["spire"]["base_url"], "http://keyhole:8000/v1")
        self.assertEqual(cfg["providers"]["spire"]["models"], {"a/b": {}, "c/d": {}})
        self.assertEqual(cfg["mcp_servers"]["novak"]["headers"], {"Authorization": "Bearer ${NOVAK_GATEWAY_KEY}"})
        self.assertEqual(cfg["terminal"], {"backend": "local"})            # untouched
        self.assertEqual(self.jfile(), {"api_url": "http://memory-proxy:8000", "bank_id": "tmeuze", "auto_recall": True})
        self.assertEqual(self.h.restarts, 1)
        self.assertEqual(len(ha.list_backups(self.h)), 1)

    def test_a_second_apply_changes_nothing_and_does_not_restart(self):
        self.apply()
        self.lines.clear()
        ha.run(self.cfg(), self.h, self.env, True, self.out)
        self.assertEqual(self.h.restarts, 1)
        self.assertIn("every declared setting matches", "\n".join(self.lines))
        self.assertEqual(len(ha.list_backups(self.h)), 1)

    def test_restart_never_leaves_hermes_running(self):
        self.reg.write_text(FILE.replace("hermes:\n", "hermes:\n  restart: never\n", 1))
        self.apply()
        self.assertEqual(self.h.restarts, 0)

    def test_a_failure_part_way_puts_everything_back(self):
        before = (self.data / "config.yaml").read_text()
        jbefore = self.jfile()
        self.h.fail_set_at = 3
        with self.assertRaises(ha.ApplyError):
            self.apply()
        self.assertEqual((self.data / "config.yaml").read_text(), before)
        self.assertEqual(self.jfile(), jbefore)
        self.assertEqual(self.h.restarts, 1)                               # back on the old settings
        self.assertIn("FAILED", "\n".join(self.lines))

    def test_a_value_that_does_not_read_back_is_undone(self):
        before = (self.data / "config.yaml").read_text()
        self.h.drop_writes = True
        with self.assertRaises(ha.ApplyError) as cm:
            self.apply()
        self.assertIn("still reads", str(cm.exception))
        self.assertEqual((self.data / "config.yaml").read_text(), before)

    def test_a_failed_config_check_is_undone(self):
        before = (self.data / "config.yaml").read_text()
        self.h.fail_check = True
        with self.assertRaises(ha.ApplyError):
            self.apply()
        self.assertEqual((self.data / "config.yaml").read_text(), before)

    def test_hermes_not_coming_back_is_undone_and_restarted_on_the_old_settings(self):
        before = (self.data / "config.yaml").read_text()
        self.h.fail_restart_times = 1                                      # the first restart does not come up
        with self.assertRaises(ha.ApplyError):
            self.apply()
        self.assertEqual((self.data / "config.yaml").read_text(), before)
        self.assertEqual(self.h.restarts, 2)
        self.assertIn("restarted on the old settings", "\n".join(self.lines))

    def test_only_the_last_ten_copies_are_kept(self):
        for i in range(12):
            ha.snapshot(self.h, self.cfg(), f"20260101T0000{i:02d}")
        self.assertEqual(len(ha.list_backups(self.h)), ha.KEEP_BACKUPS)
        self.assertEqual(ha.list_backups(self.h)[-1], "20260101T000011")


class RollbackTests(Base):
    def test_rollback_puts_back_the_newest_copy_and_restarts(self):
        before = (self.data / "config.yaml").read_text()
        ha.run(self.cfg(), self.h, self.env, True, self.out)
        self.assertNotEqual((self.data / "config.yaml").read_text(), before)
        ha.rollback(self.h, self.cfg(), None, self.out)
        self.assertEqual((self.data / "config.yaml").read_text(), before)
        self.assertEqual(self.jfile()["api_url"], "http://old")
        self.assertEqual(self.h.restarts, 2)

    def test_rollback_with_nothing_to_put_back_says_so(self):
        with self.assertRaises(ha.ApplyError):
            ha.rollback(self.h, self.cfg(), None, self.out)

    def test_an_unknown_copy_name_is_refused(self):
        ha.snapshot(self.h, self.cfg(), "20260101T000000")
        with self.assertRaises(ha.ApplyError):
            ha.rollback(self.h, self.cfg(), "nope", self.out)


class CommandLineTests(Base):
    def main(self, *args):
        self.env["HERMES_DATA_DIR"] = str(self.data)
        return ha.main(["--file", str(self.reg), *args], env=self.env, hermes_factory=lambda c, d: self.h, out=self.out)

    def test_drift_exits_1_apply_exits_0_and_then_it_matches(self):
        self.assertEqual(self.main(), 1)
        self.assertEqual(self.main("--apply"), 0)
        self.lines.clear()
        self.assertEqual(self.main(), 0)
        self.assertIn("Hermes matches the file.", self.lines[-1])

    def test_a_bad_file_exits_2_before_touching_anything(self):
        before = (self.data / "config.yaml").read_text()
        self.reg.write_text("hermes:\n  profiles:\n    default:\n      config:\n        a.api_key: sk-123\n")
        self.assertEqual(self.main("--apply"), 2)
        self.assertEqual((self.data / "config.yaml").read_text(), before)
        self.assertEqual(self.h.restarts, 0)

    def test_backups_and_rollback_commands(self):
        self.main("--apply")
        self.lines.clear()
        self.assertEqual(self.main("--backups"), 0)
        self.assertEqual(len(self.lines), 1)
        self.assertEqual(self.main("--rollback"), 0)

    def test_settings_in_dotenv_fill_in_values_but_secrets_do_not(self):
        (self.root / ".env").write_text("HOSTALIAS=kuzco\nSOME_API_KEY=hunter2\n")
        self.main("--apply")
        self.assertEqual(self.live()["providers"]["spire"]["base_url"], "http://kuzco:8000/v1")
        self.assertNotIn("SOME_API_KEY", ha.layered({}, self.root))

    def test_a_missing_data_folder_setting_is_an_error(self):
        self.env.pop("HERMES_DATA_DIR", None)
        self.assertEqual(ha.main(["--file", str(self.reg)], env=self.env, hermes_factory=lambda c, d: self.h, out=self.out), 2)


if __name__ == "__main__":
    unittest.main()
