"""Keys made for apps, and the roles that limit them (decision #89)."""
import time
import unittest

import yaml

from novak_gateway import directory, policy, roles
from novak_gateway.auth import AuthError, authenticate
from novak_gateway.directory import sha256
from test_gateway import World

CODE = ["recall", "retain", "delete_document", "update_memory"]


class Case(unittest.TestCase):
    def setUp(self):
        self.w = World(self, settings={"house": {"ha": 1, "people": ["tmeuze"]}, "web": {"people": ["tmeuze"]}})
        self.w.env.update(BRAVE_API_KEY="brave", HA_1_ADMIN_API_TOKEN="ha", GATEWAY_HA_URL="http://ha")
        self.gw = self.w.gw
        # a code memory entry of tmeuze's, served by the same stand-in as their personal one
        reg = yaml.safe_load((self.w.dir / "mcp-servers.yaml").read_text())
        base = next(s for s in reg["servers"] if s["name"] == "hs-tmeuze")
        reg["servers"].append({**base, "name": "code-memory-tmeuze"})
        self.edit("mcp-servers.yaml", reg)
        ppl = yaml.safe_load((self.w.dir / "people.yaml").read_text())
        ppl["people"]["tmeuze"]["entries"].append("code-memory-tmeuze")
        self.edit("people.yaml", ppl)

    def edit(self, name, data):
        path = self.w.dir / name
        path.write_text(data if isinstance(data, str) else yaml.safe_dump(data))
        self._bump = getattr(self, "_bump", 0) + 10
        import os
        os.utime(path, (time.time() + self._bump,) * 2)       # a change the gateway cannot miss

    def issue(self, *keys):
        self.edit("keys.yaml", {"keys": {k["id"]: {"person": "tmeuze", "key_sha256": sha256(k["secret"]),
                                                   **{f: v for f, v in k.items() if f not in ("id", "secret")}}
                                         for k in keys}})

    def login(self, secret, path=False, **headers):
        if path:
            return authenticate(self.gw.dir, headers, None, secret)
        return authenticate(self.gw.dir, {"Authorization": f"Bearer {secret}", **headers}, None)

    def with_role(self, role, **headers):
        self.issue({"id": "k-1", "secret": "secret-1", "role": role})
        return self.login("secret-1", **headers)

    def names(self, identity):
        return {t["name"] for t in self.gw.list_tools(identity)}

    def call(self, identity, tool, args=None):
        return self.gw.call_tool(identity, tool, args or {})["content"][0]["text"]

    def refused(self, identity, tool):
        return "role does not allow" in self.call(identity, tool)


class CodeMemoryTests(Case):
    def test_it_gets_saving_and_recalling_code_notes_and_nothing_else(self):
        me = self.with_role("code-memory")
        self.assertEqual(self.names(me), {"code_memory_tmeuze__recall", "code_memory_tmeuze__retain"})
        for tool in ("code_memory_tmeuze__delete_document", "hs_tmeuze__recall", "hs_tmeuze__retain",
                     "hs_household__recall", "house__house_state", "house__lights_set", "tasks__tasks_state",
                     "tmeuze__profile", "mail__mail_state", "web__search", "nothing__here", "recall"):
            self.assertTrue(self.refused(me, tool), tool)
        self.assertEqual(self.call(me, "code_memory_tmeuze__recall"), "hs-tmeuze did recall")

    def test_headers_cannot_widen_it(self):
        me = self.with_role("code-memory", **{"X-Novak-Scope": "hs-*,house,web,profile,tasks",
                                              "X-Novak-Tools": "*,web__*,hs_tmeuze__*", "X-Novak-User": "ushy"})
        self.assertEqual(self.names(me), set())
        for tool in ("hs_tmeuze__recall", "web__search", "house__lights_set"):
            self.assertTrue(self.refused(me, tool), tool)
        self.assertEqual(me.name, "tmeuze")

    def test_a_service_outside_the_role_is_not_contacted(self):
        me = self.with_role("code-memory")
        for seen in self.w.seen.values():
            seen.clear()
        self.names(me)
        self.assertEqual(self.w.seen["hs-household"], [])

    def test_a_refusal_asks_nobody(self):
        me = self.with_role("code-memory")
        self.gw._confirm = lambda *a, **k: self.fail("asked for approval")
        self.assertTrue(self.refused(me, "code_memory_tmeuze__delete_document"))
        self.assertEqual(self.gw.audit.recent(limit=1)[0]["decision"], "denied")
        self.assertEqual(self.gw.audit.recent(limit=1)[0]["via"], "key:k-1")

    def test_the_url_form_of_a_key_is_limited_too(self):
        self.issue({"id": "k-1", "secret": "secret-1", "role": "code-memory"})
        self.assertEqual(self.login("secret-1", path=True).role.name, "code-memory")


class OtherRoleTests(Case):
    def test_read_only_changes_nothing(self):
        me = self.with_role("read-only", **{"X-Novak-Tools": "*,web__*"})
        names = self.names(me)
        self.assertIn("hs_tmeuze__recall", names)
        self.assertIn("house__house_state", names)
        self.assertNotIn("web__search", names)
        for tool in ("hs_tmeuze__retain", "hs_tmeuze__delete_document", "house__lights_set",
                     "house__climate_set", "house__scene_run", "web__search"):
            self.assertNotIn(tool, names)
            self.assertTrue(self.refused(me, tool), tool)

    def test_house_control_has_the_house_and_no_personal_tools(self):
        me = self.with_role("house-control")
        names = self.names(me)
        self.assertTrue(names and all(n.startswith("house__") for n in names), names)
        self.assertIn("house__climate_set", names)
        for tool in ("hs_tmeuze__recall", "tmeuze__profile", "tasks__tasks_state"):
            self.assertTrue(self.refused(me, tool), tool)

    def test_personal_is_what_the_older_key_gets(self):
        older = self.login(self.w.keys["tmeuze"])
        self.assertIsNone(older.role)
        self.assertEqual(self.names(self.with_role("personal")), self.names(older))

    def test_no_role_reaches_another_persons_entries(self):
        for role in roles.BUILT_IN:
            self.assertFalse([n for n in self.names(self.with_role(role)) if n.startswith("hs_ushy")], role)

    def test_a_name_that_reads_and_writes_counts_as_a_write(self):
        self.assertEqual(policy.strict_kind("get_or_create_page", "read"), "modify")
        self.assertEqual(policy.strict_kind("list_and_mark_read", "read"), "modify")
        self.assertEqual(policy.strict_kind("list_documents", "read"), "read")
        self.assertEqual(policy.strict_kind("get_or_create_page", "read", {"get_or_create_page": "read"}), "read")


class RefusalTests(Case):
    def refused_login(self, **record):
        self.issue({"id": "k-1", "secret": "secret-1", "role": "personal", **record})
        with self.assertRaises(AuthError) as caught:
            self.login("secret-1")
        self.assertEqual((caught.exception.status, caught.exception.message), (401, "unrecognised credential"))

    def test_revoked_expired_or_broken_keys_are_refused(self):
        for record in ({"revoked": "2026-01-01"}, {"expires": "2000-01-01"}, {"expires": "soon"},
                       {"role": "admin"}, {"person": "nobody"}, {"role": ""}):
            self.refused_login(**record)

    def test_a_key_works_through_its_last_day(self):
        self.issue({"id": "k-1", "secret": "secret-1", "role": "personal", "expires": time.strftime("%Y-%m-%d")})
        self.assertEqual(self.login("secret-1").name, "tmeuze")

    def test_revoking_takes_effect_without_a_restart(self):
        self.with_role("personal")
        self.issue({"id": "k-1", "secret": "secret-1", "role": "personal", "revoked": "2026-01-01"})
        with self.assertRaises(AuthError):
            self.login("secret-1")

    def test_a_revocation_holds_while_another_file_is_broken(self):
        self.with_role("personal")
        self.edit("people.yaml", "people: [oops\n")
        self.issue({"id": "k-1", "secret": "secret-1", "role": "personal", "revoked": "2026-01-01"})
        with self.assertRaises(AuthError):
            self.login("secret-1")
        self.assertEqual(self.login(self.w.keys["tmeuze"]).name, "tmeuze")      # the rest still serves

    def test_an_unreadable_key_file_refuses_every_issued_key_not_the_last_good_list(self):
        self.with_role("personal")
        self.edit("keys.yaml", "keys: [oops\n")
        with self.assertRaises(AuthError):
            self.login("secret-1")
        self.assertEqual(self.login(self.w.keys["tmeuze"]).name, "tmeuze")
        self.assertTrue(any("cannot be read" in p for p in directory.validate(self.gw.dir)))


class CustomRoleTests(Case):
    def settings(self, custom):
        gw = yaml.safe_load((self.w.dir / "gateway.yaml").read_text())
        gw["gateway"]["roles"] = custom
        self.edit("gateway.yaml", gw)

    def test_a_custom_role(self):
        self.settings({"notes": {"entries": ["hs-*"], "actions": ["read"], "tools": ["*__recall"]}})
        self.assertEqual(self.names(self.with_role("notes")), {"hs_tmeuze__recall"})

    def test_a_wrong_one_is_refused_and_reported_and_builtins_cannot_be_redefined(self):
        self.settings({"code-memory": {"entries": ["*"], "actions": list(roles.KINDS)},
                       "typo": {"entries": ["*"], "actions": ["raed"]}})
        self.assertEqual(self.gw.dir.roles["code-memory"], roles.BUILT_IN["code-memory"])
        self.assertNotIn("typo", self.gw.dir.roles)
        problems = " ".join(directory.validate(self.gw.dir))
        self.assertIn("cannot be redefined", problems)
        self.assertIn("unknown raed", problems)


class LastUsedTests(Case):
    def test_use_is_recorded_at_most_once_a_minute(self):
        me = self.with_role("personal")
        now = [1000.0]
        self.gw.clock = lambda: now[0]
        read = lambda: dict(self.gw.approvals.db.execute("SELECT id,last_used FROM key_use").fetchall())
        ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        self.gw.handle(me, ping)
        now[0] = 1030.0
        self.gw.handle(me, ping)
        self.assertEqual(read(), {"k-1": 1000})
        now[0] = 1090.0
        self.gw.handle(me, ping)
        self.assertEqual(read(), {"k-1": 1090})


if __name__ == "__main__":
    unittest.main()
