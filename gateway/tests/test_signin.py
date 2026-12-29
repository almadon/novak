import hashlib
import http.client
import json
import time
import unittest
import urllib.parse

import jwt

from novak_gateway.signin import COOKIE
from test_gateway import World
from test_oidc import issuer


class SigninCase(unittest.TestCase):
    def setUp(self):
        self.idp, self.key = issuer()
        self.addCleanup(self.idp.shutdown)
        self.iss = f"http://127.0.0.1:{self.idp.server_port}"
        self.w = World(self, settings={"signin": {"issuer": self.iss, "client_id": "novak-review"}})
        self.w.env["GATEWAY_APPROVALS_CLIENT_SECRET"] = "client-secret-value"
        self.gw = self.w.gw
        self.gw.signin_http = self.idp_http
        self.challenge, self.who = None, "tmeuze"
        self.token_calls = []

    def idp_http(self, url, data=None, timeout=10):
        if url.endswith("/.well-known/openid-configuration"):
            return {"issuer": self.iss, "authorization_endpoint": self.iss + "/authorize",
                    "token_endpoint": self.iss + "/token", "jwks_uri": self.iss + "/jwks"}
        self.token_calls.append(data)
        # PKCE: the verifier sent now must be the one whose hash was sent at the start
        challenge = hashlib.sha256(data["code_verifier"].encode()).digest()
        import base64
        assert base64.urlsafe_b64encode(challenge).rstrip(b"=").decode() == self.challenge
        claims = {"iss": self.iss, "aud": "novak-review", "exp": int(time.time()) + 300, "sub": "u1",
                  "preferred_username": self.who, "nonce": self.nonce}
        return {"id_token": jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": "k1"})}

    def create(self, person="tmeuze"):
        return self.gw.approvals.create(person, "hs-tmeuze", "delete_document", {"id": "secret-arg"})

    def request(self, method, path, cookie=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.w.server.server_port)
        conn.request(method, path, headers={"Cookie": cookie} if cookie else {})
        r = conn.getresponse()
        body = r.read().decode()
        out = (r.status, dict(r.getheaders()), body)
        conn.close()
        return out

    def sign_in(self, token, who="tmeuze"):
        """The whole round trip; returns the cookie."""
        self.who = who
        status, headers, _ = self.request("GET", f"/approve/{token}")
        assert status == 302, status
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(headers["Location"]).query)
        self.challenge, self.nonce = q["code_challenge"][0], q["nonce"][0]
        status, headers, body = self.request("GET", "/auth/callback?" + urllib.parse.urlencode(
            {"code": "abc", "state": q["state"][0]}))
        if status != 302:
            return None, body
        return headers["Set-Cookie"].split(";")[0], headers


class SigninTests(SigninCase):
    def test_the_page_asks_you_to_sign_in_first(self):
        a = self.create()
        status, headers, body = self.request("GET", f"/approve/{a['token']}")
        self.assertEqual(status, 302)
        loc = urllib.parse.urlsplit(headers["Location"])
        q = urllib.parse.parse_qs(loc.query)
        self.assertEqual(loc.path, "/authorize")
        self.assertEqual((q["client_id"], q["code_challenge_method"], q["redirect_uri"]),
                         (["novak-review"], ["S256"], ["http://gw.test/auth/callback"]))
        self.assertNotIn("secret-arg", body)

    def test_signing_in_opens_your_own_request_and_you_can_answer_it(self):
        a = self.create()
        cookie, headers = self.sign_in(a["token"])
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        self.assertEqual(headers["Location"], f"http://gw.test/approve/{a['token']}")
        status, _, body = self.request("GET", f"/approve/{a['token']}", cookie)
        self.assertEqual(status, 200)
        self.assertIn("secret-arg", body)
        status, _, body = self.request("POST", f"/approve/{a['token']}/approve", cookie)
        self.assertEqual(status, 200)
        self.assertEqual(self.gw.approvals.get(a["id"])["status"], "approved")

    def test_someone_elses_request_is_refused_even_when_signed_in(self):
        a = self.create("tmeuze")
        cookie, _ = self.sign_in(a["token"], who="ushy")
        for method, path in (("GET", f"/approve/{a['token']}"), ("POST", f"/approve/{a['token']}/approve")):
            status, _, body = self.request(method, path, cookie)
            self.assertEqual(status, 403)
            self.assertNotIn("secret-arg", body)
        self.assertEqual(self.gw.approvals.get(a["id"])["status"], "pending")

    def test_answering_without_signing_in_does_nothing(self):
        a = self.create()
        self.assertEqual(self.request("POST", f"/approve/{a['token']}/approve")[0], 401)
        self.assertEqual(self.request("POST", f"/approve/{a['token']}/deny", f"{COOKIE}=forged.value")[0], 401)
        self.assertEqual(self.gw.approvals.get(a["id"])["status"], "pending")

    def test_a_cookie_cannot_be_forged_or_kept_past_its_time(self):
        a = self.create()
        cookie, _ = self.sign_in(a["token"])
        value = cookie.split("=", 1)[1]
        tampered = f"{COOKIE}={value[:-3]}AAA"
        self.assertEqual(self.request("GET", f"/approve/{a['token']}", tampered)[0], 302)
        real = self.gw.clock
        self.gw.clock = lambda: real() + 9 * 3600
        self.assertEqual(self.request("GET", f"/approve/{a['token']}", cookie)[0], 302)

    def test_a_failed_sign_in_says_why_and_signs_nobody_in(self):
        a = self.create()
        self.sign_in(a["token"])                                  # leaves one good sign-in behind
        cookie, body = self.sign_in(a["token"], who="stranger")
        self.assertIsNone(cookie)
        self.assertIn("not a person", body)
        self.assertEqual(self.request("GET", "/auth/callback?code=x&state=unknown")[0], 400)
        self.assertEqual(self.request("GET", "/auth/callback?error=access_denied")[0], 400)

    def test_an_unknown_link_is_not_found_without_a_sign_in(self):
        self.assertEqual(self.request("GET", "/approve/nope")[0], 404)

    def test_the_phone_buttons_need_no_sign_in(self):
        a = self.create()
        conn = http.client.HTTPConnection("127.0.0.1", self.w.server.server_port)
        conn.request("POST", f"/decide/{a['token']}/approve")
        self.assertEqual(conn.getresponse().status, 200)
        self.assertEqual(self.gw.approvals.get(a["id"])["status"], "approved")

    def test_the_review_link_uses_the_public_address_when_there_is_one(self):
        self.w.env["GATEWAY_APPROVAL_URL"] = "https://approve.example"
        seen = []
        self.gw.notifier = lambda *a: seen.append(a[-1]) or "test"
        self.gw.dir.settings["confirm_timeout_s"] = 0.2
        self.w.call("hs_tmeuze__delete_document", {"id": "x"}, token=self.w.keys["tmeuze"])
        self.assertTrue(seen[0].startswith("https://approve.example/approve/"), seen)


class NotConfiguredTests(unittest.TestCase):
    def test_without_signin_the_page_opens_by_its_link_as_before(self):
        w = World(self)
        a = w.gw.approvals.create("tmeuze", "hs-tmeuze", "delete_document", {"id": "x"})
        conn = http.client.HTTPConnection("127.0.0.1", w.server.server_port)
        conn.request("GET", f"/approve/{a['token']}")
        self.assertEqual(conn.getresponse().status, 200)

    def test_a_missing_client_secret_leaves_it_off_rather_than_half_on(self):
        w = World(self, settings={"signin": {"issuer": "http://x", "client_id": "c"}})
        self.assertIsNone(w.gw.signin())


if __name__ == "__main__":
    unittest.main()
