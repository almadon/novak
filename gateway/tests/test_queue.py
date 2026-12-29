import json
import threading
import time
import unittest

from test_gateway import World

QUEUE = {"hours": 24, "max_waiting": 2,
         "checks": [{"entries": "hs-*", "tools": ["delete_document"], "read": {"tool": "recall", "args": {"query": "{id}"}}}]}


class QueueCase(unittest.TestCase):
    def setUp(self):
        self.informed = []
        self.w = World(self, confirm_timeout=0.3, settings={"queue": QUEUE})
        self.gw = self.w.gw
        self.gw.informer = lambda *a: self.informed.append(a) or "test"
        self.item = {"text": "version one"}
        self.gw._fingerprint_text = None
        original = self.gw._upstream

        def upstream(entry):
            real = original(entry)
            outer = self

            class Wrap:
                def call(self, method, params):
                    if params["name"] == "recall":      # what the item looks like now
                        return {"content": [{"type": "text", "text": outer.item["text"]}]}
                    return real.call(method, params)
            return Wrap()
        self.gw._upstream = upstream

    def delete(self, doc="d1"):
        code, r = self.w.call("hs_tmeuze__delete_document", {"id": doc}, token=self.w.keys["tmeuze"])
        return r["result"]

    def deletes(self):
        return [p for m, a, p in self.w.seen["hs-tmeuze"] if m == "tools/call" and p["name"] == "delete_document"]

    def open_row(self, status):
        rows = self.gw.approvals.listing("tmeuze")["pending"]
        return [r for r in rows if r["status"] == status]

    def approve_latest(self):
        row = self.gw.approvals.db.execute("SELECT id,token FROM approvals ORDER BY id DESC LIMIT 1").fetchone()
        return self.gw.decide(row["id"], True), row["id"]

    def told(self, secs=5):
        """The last notification to the person (it follows the outcome by a moment)."""
        end = time.time() + secs
        while time.time() < end and not self.informed:
            time.sleep(0.02)
        self.assertTrue(self.informed, "the person was never told")
        return self.informed[-1][5]

    def wait_outcome(self, aid, secs=5):
        end = time.time() + secs
        while time.time() < end:
            row = self.gw.approvals.get(aid)
            if row["outcome"] and row["outcome"] != "running":
                return row["outcome"]
            time.sleep(0.02)
        self.fail("it never finished")


class QueueTests(QueueCase):
    def test_no_answer_queues_and_tells_the_caller_nothing_changed(self):
        r = self.delete()
        self.assertFalse(r.get("isError"))
        self.assertIn("Nothing has been changed", r["content"][0]["text"])
        self.assertEqual(self.deletes(), [])
        self.assertEqual(len(self.open_row("queued")), 1)

    def test_a_late_yes_runs_it_once_and_tells_the_person(self):
        self.delete()
        ok, aid = self.approve_latest()
        self.assertTrue(ok)
        self.assertEqual(self.wait_outcome(aid), "done")
        self.assertEqual(len(self.deletes()), 1)
        self.assertEqual(self.deletes()[0]["arguments"], {"id": "d1"})
        self.assertIn("Done", self.told())
        self.assertFalse(self.gw.decide(aid, True))              # a second tap does nothing
        self.gw.run_queued(aid)
        self.assertEqual(len(self.deletes()), 1)

    def test_a_changed_item_is_not_deleted(self):
        self.delete()
        self.item["text"] = "someone edited it"
        ok, aid = self.approve_latest()
        self.assertTrue(ok)
        self.assertTrue(self.wait_outcome(aid).startswith("skipped"))
        self.assertEqual(self.deletes(), [])
        self.assertIn("changed", self.told())

    def test_a_late_no_runs_nothing(self):
        self.delete()
        row = self.gw.approvals.db.execute("SELECT id FROM approvals ORDER BY id DESC LIMIT 1").fetchone()
        self.assertTrue(self.gw.decide(row["id"], False))
        time.sleep(0.1)
        self.assertEqual(self.deletes(), [])

    def test_it_expires_after_the_wait(self):
        self.delete()
        self.w.gw.clock = lambda: time.time() + 25 * 3600
        row = self.gw.approvals.db.execute("SELECT id FROM approvals ORDER BY id DESC LIMIT 1").fetchone()
        self.gw.approvals.clock = self.w.gw.clock
        self.assertFalse(self.gw.decide(row["id"], True))
        self.assertEqual(self.deletes(), [])

    def test_a_repeat_does_not_add_another_and_the_number_waiting_is_capped(self):
        self.delete("a")
        self.assertIn("already waiting", self.delete("a")["content"][0]["text"])
        self.delete("b")
        self.assertEqual(len(self.open_row("queued")), 2)
        r = self.delete("c")                                     # over the cap: held as before, so it expires
        self.assertTrue(r["isError"])
        self.assertEqual(len(self.open_row("queued")), 2)

    def test_it_survives_a_restart_and_does_not_run_twice(self):
        self.delete()
        ok, aid = self.approve_latest()
        self.wait_outcome(aid)
        from novak_gateway.approvals import Approvals
        again = Approvals(str(self.w.dir / "approvals.db"))
        self.assertEqual(again.get(aid)["outcome"], "done")
        self.assertFalse(again.claim(aid))

    def test_unreadable_items_are_not_queued(self):
        self.item["text"] = ""                                  # nothing to compare against
        r = self.delete()
        self.assertTrue(r["isError"])
        self.assertEqual(self.open_row("queued"), [])

    def test_a_tool_with_no_check_is_never_queued(self):
        code, r = self.w.call("hs_tmeuze__retain", {"x": 1}, token=self.w.keys["tmeuze"])
        self.assertEqual(self.open_row("queued"), [])


class UnsentTests(unittest.TestCase):
    def test_a_notification_that_cannot_be_sent_fails_at_once(self):
        def broken(*a):
            raise RuntimeError("ntfy is down")
        w = World(self, confirm_timeout=30, notifier=broken)
        t0 = time.time()
        code, r = w.call("hs_tmeuze__delete_document", {"id": "x"}, token=w.keys["tmeuze"])
        self.assertLess(time.time() - t0, 3)
        self.assertTrue(r["result"]["isError"])
        self.assertIn("could not be sent", r["result"]["content"][0]["text"])
        self.assertEqual([p for m, a, p in w.seen["hs-tmeuze"] if p and p.get("name") == "delete_document"], [])

    def test_no_channel_is_the_same(self):
        w = World(self, confirm_timeout=30, notifier=lambda *a: "no notification channel configured")
        code, r = w.call("hs_tmeuze__delete_document", {"id": "x"}, token=w.keys["tmeuze"])
        self.assertIn("could not be sent", r["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
