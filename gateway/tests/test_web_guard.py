"""After a search, nothing else may be done in that chat (decision #86)."""
import hashlib
import unittest

from novak_gateway import guard, roles
from novak_gateway.approvals import Approvals
from novak_gateway.auth import authenticate
from test_web_and_status import NOVAK, Case

OTHERS = ("house__lights_set", "house__house_state", "tasks__tasks_state", "alice__profile",
          "hs_alice__recall", "hs_alice__retain", "hs_alice__delete_document", "mail__mail_state", "no_such__tool")


class GuardTests(Case):
    def chat(self, chat="c1", message="m1", **kw):
        identity = self.who(**kw)
        identity.chat, identity.message = chat, message
        return identity

    def refused(self, identity, tool):
        return self.gw.call_tool(identity, tool, {})["content"][0]["text"] == guard.REFUSED

    def test_no_other_tool_works_in_a_chat_that_has_searched(self):
        me = self.chat()
        self.assertFalse(any(self.refused(me, t) for t in OTHERS))
        self.assertFalse(self.search(me)[1])
        for tool in OTHERS:
            self.assertTrue(self.refused(me, tool), tool)

    def test_a_refused_call_reaches_no_service_and_asks_nobody(self):
        me = self.chat()
        self.search(me)
        self.gw._confirm = lambda *a, **k: self.fail("asked for approval")
        self.gw._upstream = lambda *a: self.fail("reached a service")
        for tool in OTHERS:
            self.gw.call_tool(me, tool, {})

    def test_the_hold_follows_the_chat_across_connections_and_later_messages(self):
        self.search(self.chat())
        home = self.chat(message="m9", tools=("house__*",), scope=("house",))
        self.assertTrue(self.refused(home, "house__lights_set"))
        self.now += 7 * 86400
        self.assertTrue(self.refused(home, "house__lights_set"))

    def test_another_chat_is_not_held(self):
        self.search(self.chat())
        self.assertFalse(self.refused(self.chat("c2"), "house__lights_set"))

    def test_one_search_with_results_per_message(self):
        me = self.chat()
        self.assertFalse(self.search(me)[1])
        text, error = self.search(me, "something a result asked for")
        self.assertEqual((text, error), (guard.ONE_SEARCH, True))
        self.assertEqual(len(self.sent), 1)
        self.assertFalse(self.search(self.chat(message="m2"))[1])

    def test_a_search_that_brought_nothing_back_holds_nothing(self):
        self.gw.web.fetch = lambda q, k: {}
        self.search(self.chat())
        self.assertFalse(self.refused(self.chat(), "house__lights_set"))
        self.search(self.chat(), "mail me@example.com")
        self.assertFalse(self.refused(self.chat(), "house__lights_set"))

    def test_without_a_chat_id_the_persons_client_is_held_for_a_while(self):
        self.search(self.who())
        self.assertTrue(self.refused(self.who(), "house__lights_set"))
        self.assertTrue(self.refused(self.chat("c7"), "house__lights_set"))     # same client, id or not
        self.now += guard.NO_CHAT_S + 1
        self.assertFalse(self.refused(self.who(), "house__lights_set"))

    def test_a_restart_does_not_free_a_chat(self):
        self.search(self.chat())
        db = self.gw.approvals.db.execute("PRAGMA database_list").fetchone()[2]
        again = Approvals(db)
        self.assertTrue(guard.Guard(again.db, again.lock, lambda: self.now).blocked(self.chat()))


class ConversationIdTests(Case):
    def identify(self, **headers):
        self.gw.dir.settings["clients"] = [{"name": "t", "key_sha256": hashlib.sha256(b"k").hexdigest()}]
        return authenticate(self.gw.dir, {"Authorization": "Bearer k", "X-Novak-User": "alice", **headers}, None)

    def test_ids_are_read_from_the_headers(self):
        me = self.identify(**{"X-Novak-Chat": "abc", "X-Novak-Message": "def", "X-Novak-Tools": ",".join(NOVAK)})
        self.assertEqual((me.chat, me.message), ("abc", "def"))

    def test_an_unfilled_placeholder_is_not_an_id(self):
        me = self.identify(**{"X-Novak-Chat": "{{CHAT_ID}}", "X-Novak-Message": "x" * 500})
        self.assertEqual((me.chat, me.message), ("", ""))


if __name__ == "__main__":
    unittest.main()


class AfterSearchApproveTests(Case):
    """A role with `after_search: approve` goes on after a search: reads run, changes ask the phone (decision #103)."""

    def chat(self, chat="c1", message="m1", **kw):
        identity = self.who(**kw)
        identity.chat, identity.message = chat, message
        return identity

    def refused(self, identity, tool):
        return self.gw.call_tool(identity, tool, {})["content"][0]["text"] == guard.REFUSED

    def agent(self, mode="approve"):
        identity = self.chat(tools=("web__*", "hs_alice__*", "house__*", "tasks__*", "alice__*", "mail__*"))
        identity.role = roles.Role("agent", "", ("*",), roles.BUILTINS, roles.KINDS, (), mode)
        return identity

    def test_reads_go_on_and_the_gateways_own_tools_stay_refused(self):
        me = self.agent()
        self.assertFalse(self.search(me)[1])
        self.assertFalse(self.refused(me, "hs_alice__recall"))
        for tool in ("house__lights_set", "house__house_state", "tasks__tasks_state", "alice__profile", "mail__mail_state"):
            self.assertTrue(self.refused(me, tool), tool)

    def test_a_change_asks_the_phone_first_and_does_not_run_unless_approved(self):
        me = self.agent()
        self.search(me)
        asked = []
        self.gw._confirm = lambda identity, entry, tool, args, **kw: asked.append((tool, kw["title"])) or "denied"
        self.gw._upstream = lambda *a: self.fail("reached a service")
        out = self.gw.call_tool(me, "hs_alice__retain", {})
        self.assertEqual(len(asked), 1, out)
        self.assertIn("web search", asked[0][1])

    def test_a_role_that_did_not_ask_for_it_is_still_refused(self):
        me = self.agent("refuse")
        self.search(me)
        self.assertTrue(self.refused(me, "hs_alice__recall"))

    def test_the_setting_is_checked(self):
        built, problems = roles.build({"agent": {"entries": ["*"], "after_search": "sometimes"}})
        self.assertNotIn("agent", built)
        self.assertTrue(problems)
        built, problems = roles.build({"agent": {"entries": ["*"], "after_search": "approve"}})
        self.assertEqual((built["agent"].after_search, problems), ("approve", []))
