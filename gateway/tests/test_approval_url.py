import threading
import unittest
import urllib.error
import urllib.request

from novak_gateway import notify
from novak_gateway.server import make_server
from test_gateway import World


class ButtonAddressTests(unittest.TestCase):
    def send(self, **cfg):
        sent = []
        notify.send({}, {"kind": "ntfy", "url": "http://n", "topic": "t", **cfg}, "", "", "T", "B",
                    "http://gw/approve/abc", post=lambda *a: sent.append(a))
        body = sent[0][3]
        return [a["url"] for a in body["actions"] if a["action"] == "view"][0], \
            [a["url"] for a in body["actions"] if a["action"] == "http"]

    def test_buttons_use_their_own_address_and_the_review_page_does_not(self):
        click, buttons = self.send(buttons_url="https://pub/decide/abc")
        self.assertEqual(click, "http://gw/approve/abc")
        self.assertEqual(buttons, ["https://pub/decide/abc/approve", "https://pub/decide/abc/deny"])

    def test_without_one_the_buttons_are_as_before(self):
        self.assertEqual(self.send(buttons_url="")[1],
                         ["http://gw/approve/abc/approve", "http://gw/approve/abc/deny"])


class DecidePathTests(unittest.TestCase):
    def setUp(self):
        self.gw = World(self).gw
        self.server = make_server(self.gw, None, "127.0.0.1", 0)
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def post(self, path):
        url = "http://127.0.0.1:%d%s" % (self.server.server_address[1], path)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=b"", method="POST"), timeout=5) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode()

    def test_decides_once_and_tells_nothing_about_the_request(self):
        a = self.gw.approvals.create("tmeuze", "notes", "delete_document", {"id": "secret-argument"})
        self.assertEqual(self.post(f"/decide/{a['token']}/approve"), (200, "Recorded."))
        self.assertEqual(self.post(f"/decide/{a['token']}/deny"), (409, "Already decided."))
        self.assertEqual(self.gw.approvals.get(a["id"])["status"], "approved")

    def test_unknown_token(self):
        self.assertEqual(self.post("/decide/nope/approve")[0], 404)


if __name__ == "__main__":
    unittest.main()
