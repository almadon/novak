"""Signing in to the approval review page with Pocket ID (OpenID Connect, authorization code with PKCE).

The page says what is being asked for, so it opens only for the person the request belongs to. The
notification's Approve and Deny buttons do not use this (they cannot sign in): they carry the one-time token
and are handled by /decide/. Off unless `signin:` is in gateway.yaml.

Nothing is kept on disk. A session is a signed cookie; the secret that signs it is made when the gateway
starts, so a restart signs everyone out, which costs one more tap.
"""
import base64
import hashlib
import hmac
import json
import secrets
import time
import urllib.parse
import urllib.request

COOKIE = "novak_session"
SESSION_S = 8 * 3600
STATE_S = 600


class SignInError(Exception):
    pass


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def default_http(url, data=None, timeout=10):
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode() if data else None,
                                 headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


class Shared:
    """What outlives a single request: the cookie-signing secret and the sign-ins in progress."""

    def __init__(self):
        self.secret = secrets.token_bytes(32)
        self.pending: dict[str, dict] = {}
        self.discovery: tuple[float, dict] | None = None
        self.jwks = None


class SignIn:
    def __init__(self, settings: dict, env, base: str, shared: Shared, find_person, http=default_http,
                 clock=time.time, claim: str = "preferred_username"):
        cfg = settings or {}
        self.issuer = str(cfg.get("issuer") or "").rstrip("/")
        self.client_id = str(cfg.get("client_id") or "")
        self.client_secret = env.get("GATEWAY_APPROVALS_CLIENT_SECRET", "")
        self.base, self.shared, self.find_person = base.rstrip("/"), shared, find_person
        self.http, self.clock, self.claim = http, clock, claim
        self.secure = self.base.startswith("https://")

    @property
    def configured(self) -> bool:
        return bool(self.issuer and self.client_id and self.client_secret
                    and self.client_secret not in ("set-in-keychain", "EDIT-ME", "changeme"))

    @property
    def callback(self) -> str:
        return f"{self.base}/auth/callback"

    # session cookie -----------------------------------------------------------
    def _sign(self, payload: str) -> str:
        return _b64(hmac.new(self.shared.secret, payload.encode(), hashlib.sha256).digest())

    def cookie_header(self, person: str) -> str:
        payload = _b64(json.dumps({"p": person, "exp": int(self.clock()) + SESSION_S}).encode())
        flags = "; HttpOnly; SameSite=Lax; Path=/; Max-Age=%d" % SESSION_S + ("; Secure" if self.secure else "")
        return f"{COOKIE}={payload}.{self._sign(payload)}{flags}"

    def person_from(self, cookie_header: str) -> str | None:
        for part in (cookie_header or "").split(";"):
            name, _, value = part.strip().partition("=")
            if name != COOKIE or "." not in value:
                continue
            payload, _, sig = value.partition(".")
            if not hmac.compare_digest(sig, self._sign(payload)):
                return None
            try:
                data = json.loads(_unb64(payload))
            except ValueError:
                return None
            return data["p"] if data.get("exp", 0) > self.clock() else None
        return None

    # the sign-in -------------------------------------------------------------
    def _discovery(self) -> dict:
        cached = self.shared.discovery
        if not cached or cached[0] < self.clock():
            doc = self.http(f"{self.issuer}/.well-known/openid-configuration")
            self.shared.discovery = (self.clock() + 3600, doc)
            self.shared.jwks = None
        return self.shared.discovery[1]

    def start(self, return_to: str) -> str:
        """Where to send a person who is not signed in: Pocket ID's sign-in page."""
        now = self.clock()
        for k in [k for k, v in self.shared.pending.items() if v["exp"] < now]:
            del self.shared.pending[k]
        if len(self.shared.pending) > 200:                       # nobody is signing in 200 times in ten minutes
            raise SignInError("too many sign-ins at once")
        state, verifier, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(48), secrets.token_urlsafe(16)
        self.shared.pending[state] = {"verifier": verifier, "nonce": nonce, "return": return_to, "exp": now + STATE_S}
        challenge = _b64(hashlib.sha256(verifier.encode()).digest())
        query = urllib.parse.urlencode({
            "response_type": "code", "client_id": self.client_id, "redirect_uri": self.callback,
            "scope": "openid profile email", "state": state, "nonce": nonce,
            "code_challenge": challenge, "code_challenge_method": "S256"})
        return f"{self._discovery()['authorization_endpoint']}?{query}"

    def finish(self, code: str, state: str) -> tuple[str, str]:
        """The person is back from Pocket ID: (their name in Novak's directory, where they were going)."""
        pending = self.shared.pending.pop(state, None)
        if not pending or pending["exp"] < self.clock():
            raise SignInError("this sign-in expired; open the link again")
        doc = self._discovery()
        answer = self.http(doc["token_endpoint"], {
            "grant_type": "authorization_code", "code": code, "redirect_uri": self.callback,
            "client_id": self.client_id, "client_secret": self.client_secret, "code_verifier": pending["verifier"]})
        claims = self._claims(answer.get("id_token", ""), doc, pending["nonce"])
        who = claims.get(self.claim) or claims.get("email") or claims.get("sub")
        person = self.find_person(str(who or ""))
        if not person:
            raise SignInError("you are signed in, but you are not a person in Novak's directory")
        return person.name, pending["return"]

    def _claims(self, token: str, doc: dict, nonce: str) -> dict:
        import jwt
        try:
            if self.shared.jwks is None:
                self.shared.jwks = jwt.PyJWKClient(doc["jwks_uri"])
            key = self.shared.jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(token, key, algorithms=["RS256", "ES256", "EdDSA"], audience=self.client_id,
                                issuer=self.issuer, options={"require": ["exp", "iss", "aud"]})
        except jwt.PyJWTError as exc:
            raise SignInError(f"the sign-in was not accepted: {exc}")
        if not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
            raise SignInError("the sign-in was not accepted: wrong nonce")
        return claims
