"""HTTP surface: the MCP endpoints, the approval page, and OAuth discovery."""
import html
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .signin import SignInError
from .auth import AuthError, authenticate
from .changes import ChangeError
from . import roles as roles_mod
from .directory import key_matches, validate


def make_server(gw, oidc, host="0.0.0.0", port=8000):
    public = gw.public_url

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="application/json", headers=None):
            payload = body if isinstance(body, bytes) else (
                body.encode() if isinstance(body, str) else json.dumps(body).encode())
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(payload)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(payload)

        def _auth_failure(self, exc: AuthError):
            hdr = {}
            if exc.status == 401 and oidc:
                hdr["WWW-Authenticate"] = f'Bearer resource_metadata="{public}/.well-known/oauth-protected-resource"'
            self._send(exc.status, {"error": exc.message}, headers=hdr)

        # GET ------------------------------------------------------------------
        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/healthz":
                return self._send(200, {"ok": True})
            if path == "/.well-known/oauth-protected-resource" and oidc:
                return self._send(200, {"resource": f"{public}/mcp",
                                        "authorization_servers": [oidc.issuer],
                                        "bearer_methods_supported": ["header"]})
            if path == "/admin/today":
                return self._admin_today()
            if path == "/admin/clients":
                return self._admin_clients()
            if path == "/admin/actions":
                return self._admin_actions()
            if path == "/admin/tools":
                return self._admin_tools()
            if path == "/admin/access":
                return self._admin_access()
            if path == "/admin/overview":
                return self._admin_overview()
            if path == "/auth/callback":
                return self._signin_callback()
            if m := re.fullmatch(r"/approve/([\w-]+)", path):
                if not self._review_allowed(m.group(1)):
                    return
                return self._approval_page(m.group(1))
            if path.startswith("/mcp"):
                return self._send(405, {"error": "this endpoint takes POST"}, headers={"Allow": "POST"})
            self._send(404, {"error": "not found"})

        def _admin_today(self):
            """Read-only status for the console. Its own key (gateway.yaml admin.key_sha256), which opens
            this one path and nothing else: it cannot call a tool, read an argument or decide an approval."""
            auth = self.headers.get("Authorization", "")
            token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
            if not key_matches(token, (gw.dir.settings.get("admin") or {}).get("key_sha256")):
                return self._send(401, {"error": "admin key required"})
            q = parse_qs(urlsplit(self.path).query)
            person = (q.get("person") or [None])[0]
            if person is not None and person not in gw.dir.people:
                return self._send(404, {"error": "no such person"})
            lt = time.localtime()
            since = int(time.mktime(lt[:3] + (0, 0, 0) + lt[6:]))
            summary = gw.audit.summary(since, person)
            self._send(200, {
                "now": int(time.time()), "person": person,
                "gateway": {"people": len(gw.dir.people), "entries": len(gw.dir.entries),
                            "problems": [] if person else validate(gw.dir)},
                "approvals": gw.approvals.listing(person), "activity": summary},
                headers={"Cache-Control": "no-store"})

        def _admin_clients(self):
            """What Hermes and Open WebUI have installed, as `novak clients report` last wrote it. Read-only, same
            key as /admin/today (decision #104). The file is made on the host; this only passes it on."""
            auth = self.headers.get("Authorization", "")
            token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
            if not key_matches(token, (gw.dir.settings.get("admin") or {}).get("key_sha256")):
                return self._send(401, {"error": "admin key required"})
            path = Path(os.environ.get("GATEWAY_STATUS_DIR", "/status")) / "clients.json"
            try:
                data = json.loads(path.read_text())
            except (OSError, ValueError):
                return self._send(404, {"error": "no clients report yet: run `novak clients report`"})
            self._send(200, {"now": int(time.time()), "report": data}, headers={"Cache-Control": "no-store"})

        def _admin_tools(self):
            """Every entry the gateway knows, who has it, which roles reach it and how it has been used in the
            last 7 days (decision #106). Read-only, admin key. Addresses and credentials are never sent."""
            auth = self.headers.get("Authorization", "")
            token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
            if not key_matches(token, (gw.dir.settings.get("admin") or {}).get("key_sha256")):
                return self._send(401, {"error": "admin key required"})
            now = int(time.time())
            used = gw.audit.by_entry(now - 7 * 86400)
            people = gw.dir.people.values()
            entries = [{
                "name": e.name, "kind": e.kind, "user": e.user or "", "instance_name": e.instance_name or "", "org": e.org or "", "service": e.service or "", "instance": e.instance or "",
                "has_credential": bool(e.token_env),
                "people": sorted(p.name for p in people if e.name in p.entries),
                "household": e.name in gw.dir.household_entries,
                "roles": sorted(r.name for r in gw.dir.roles.values() if r.allows_entry(e.name)),
                "calls": used.get(e.name, {}).get("calls", 0),
                "errors": used.get(e.name, {}).get("errors", 0),
                "last": used.get(e.name, {}).get("last"),
            } for e in sorted(gw.dir.entries.values(), key=lambda x: x.name)]
            self._send(200, {"now": now, "days": 7, "entries": entries, "disabled": list(gw.dir.disabled)}, headers={"Cache-Control": "no-store"})

        def _admin_access(self):
            """Who exists, which keys have been issued for apps and what each role lets a key do (decision #107).
            Read-only, admin key. No key, hash, email or address is sent: only ids, labels, roles and dates."""
            auth = self.headers.get("Authorization", "")
            token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
            if not key_matches(token, (gw.dir.settings.get("admin") or {}).get("key_sha256")):
                return self._send(401, {"error": "admin key required"})
            now = int(time.time())
            today = time.strftime("%Y-%m-%d", time.gmtime(now))
            people = [{
                "name": p.name, "entries": sorted(p.entries), "has_key": bool(p.key_sha256),
                "keys": [{"id": k.id, "role": k.role, "label": k.label, "expires": k.expires,
                          "revoked": bool(k.revoked), "live": k.live(today)}
                         for k in gw.dir.keys if k.person == p.name],
            } for p in sorted(gw.dir.people.values(), key=lambda x: x.name)]
            roles = [{"name": r.name, "description": r.description, "entries": list(r.entries), "builtin": list(r.builtin),
                      "actions": list(r.actions), "tools": list(r.tools), "after_search": r.after_search,
                      "built_in": r.name in roles_mod.BUILT_IN} for r in sorted(gw.dir.roles.values(), key=lambda x: x.name)]
            self._send(200, {"now": now, "people": people, "roles": roles}, headers={"Cache-Control": "no-store"})

        def _admin_overview(self):
            """Is the stack up (the host's `overview.json`) and what the gateway itself sees: what it left out
            when it loaded its files, and how many approvals wait (decision #108). Read-only, admin key."""
            auth = self.headers.get("Authorization", "")
            token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
            if not key_matches(token, (gw.dir.settings.get("admin") or {}).get("key_sha256")):
                return self._send(401, {"error": "admin key required"})
            try:
                host = json.loads((Path(os.environ.get("GATEWAY_STATUS_DIR", "/status")) / "overview.json").read_text())
            except (OSError, ValueError):
                host = None
            self._send(200, {"now": int(time.time()), "host": host,
                             "gateway": {"problems": [str(p)[:200] for p in gw.dir.problems[:20]],
                                         "pending_approvals": len(gw.approvals.listing()["pending"]),
                                         "entries": len(gw.dir.entries), "people": len(gw.dir.people)}},
                       headers={"Cache-Control": "no-store"})

        def _admin_actions(self):
            """What the console asked the host to do and how it went (decision #105). Read-only, admin key."""
            auth = self.headers.get("Authorization", "")
            token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
            if not key_matches(token, (gw.dir.settings.get("admin") or {}).get("key_sha256")):
                return self._send(401, {"error": "admin key required"})
            self._send(200, {"now": int(time.time()), "actions": gw.host.recent()}, headers={"Cache-Control": "no-store"})

        def _admin_change(self):
            """The console asking for a change on a person's behalf. Held for that person's yes on their phone."""
            auth = self.headers.get("Authorization", "")
            token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
            if not key_matches(token, (gw.dir.settings.get("admin") or {}).get("change_key_sha256")):
                return self._send(401, {"error": "change key required"})
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 8192:
                return self._send(400, {"error": "bad body"})
            try:
                body = json.loads(self.rfile.read(length))
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self._send(400, {"error": "not JSON"})
            try:
                gw.changes.request(str(body.get("person", "")), str(body.get("action", "")),
                                   {k: v for k, v in body.items() if k not in ("person", "action")})
            except ChangeError as exc:
                return self._send(exc.status, {"error": exc.message})
            self._send(202, {"status": "asked"})

        def _redirect(self, to, headers=None):
            self._send(302, b"", "text/plain", {"Location": to, "Cache-Control": "no-store", **(headers or {})})

        def _review_allowed(self, token, post=False) -> bool:
            """With Pocket ID sign-in on, the review page and its buttons are for the person the request
            belongs to. Sends the reply itself when the answer is no."""
            a = gw.approvals.by_token(token)
            if not a:
                self._send(404, "Not found", "text/plain")
                return False
            si = gw.signin()
            if not si:
                return True
            who = si.person_from(self.headers.get("Cookie", ""))
            if who == a["person"]:
                return True
            if who:
                self._send(403, "This request is not yours to answer.", "text/plain")
            elif post:
                self._send(401, "Sign in first: open the review link again.", "text/plain")
            else:
                try:
                    self._redirect(si.start(f"/approve/{token}"))
                except Exception:
                    self._send(503, "Sign-in is not available right now.", "text/plain")
            return False

        def _signin_callback(self):
            si = gw.signin()
            if not si:
                return self._send(404, "Not found", "text/plain")
            q = parse_qs(urlsplit(self.path).query)
            try:
                if q.get("error"):
                    raise SignInError("sign-in was cancelled or refused")
                person, back = si.finish((q.get("code") or [""])[0], (q.get("state") or [""])[0])
            except SignInError as exc:
                return self._send(400, f"Could not sign in: {exc}", "text/plain")
            except Exception:
                return self._send(502, "Could not sign in: Pocket ID did not answer properly.", "text/plain")
            self._redirect(si.base + back, {"Set-Cookie": si.cookie_header(person)})

        def _approval_page(self, token, note=""):
            a = gw.approvals.by_token(token)
            if not a:
                return self._send(404, "Not found", "text/plain")
            args = json.loads(a["args"] or "{}")
            shown = html.escape(json.dumps(args, indent=2)[:1500])
            buttons = ""
            if a["status"] in ("pending", "queued"):
                buttons = "".join(
                    f'<form method="post" action="/approve/{token}/{x}"><button>{x.title()}</button></form>'
                    for x in ("approve", "deny"))
            else:
                buttons = f"<p><em>{html.escape(a['status'])}</em></p>"
            page = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
                    "<title>Confirm</title><style>body{font:16px system-ui;margin:1rem auto;max-width:34rem;padding:0 1rem}"
                    "pre{background:#8881;padding:.7rem;overflow:auto}form{display:inline}"
                    "button{font-size:1rem;padding:.5rem 1.2rem;margin:.4rem .6rem 0 0}</style>"
                    f"<h1>Confirm: {html.escape(a['tool'].replace('_', ' '))}</h1>"
                    f"<p>{html.escape(a['person'])} asked, through {html.escape(a['entry'])}.</p>"
                    + (f"<p>{html.escape(note)}</p>" if note else "")
                    + f"<pre>{shown}</pre>{buttons}")
            self._send(200, page, "text/html; charset=utf-8")

        # POST -----------------------------------------------------------------
        def do_POST(self):
            path = self.path.split("?", 1)[0]
            # The one path meant to be published beyond the tailnet (GATEWAY_APPROVAL_URL): it decides and
            # says only that it did. The page above, with what was asked for, is not reachable through it.
            if m := re.fullmatch(r"/decide/([\w-]+)/(approve|deny)", path):
                a = gw.approvals.by_token(m.group(1))
                if not a:
                    return self._send(404, "Not found", "text/plain")
                done = gw.decide(a["id"], m.group(2) == "approve")
                return self._send(200 if done else 409, "Recorded." if done else "Already decided.", "text/plain")
            if m := re.fullmatch(r"/approve/([\w-]+)/(approve|deny)", path):
                if not self._review_allowed(m.group(1), post=True):
                    return
                a = gw.approvals.by_token(m.group(1))
                done = gw.decide(a["id"], m.group(2) == "approve")
                return self._approval_page(m.group(1), "Recorded." if done else f"Already {a['status']}.")
            if path == "/admin/changes":
                return self._admin_change()
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 4 * 1024 * 1024:
                return self._send(400, {"error": "bad body"})
            try:
                body = json.loads(self.rfile.read(length))
            except ValueError:
                return self._send(400, {"error": "not JSON"})
            hm = re.fullmatch(r"/mcp/household(?:/k/([\w-]+))?", path)   # key in the URL for clients that cannot send headers
            household = hm is not None
            km = re.fullmatch(r"/mcp/k/([\w-]+)", path)
            if not (path == "/mcp" or household or km):
                return self._send(404, {"error": "not found"})
            try:
                ident = authenticate(gw.dir, self.headers, oidc,
                                     km.group(1) if km else (hm.group(1) if hm else None), household)
            except AuthError as exc:
                return self._auth_failure(exc)
            msgs = body if isinstance(body, list) else [body]
            replies = [r for r in (gw.handle(ident, m) for m in msgs if isinstance(m, dict)) if r]
            if not replies:
                return self._send(202, b"", "application/json")
            self._send(200, replies if isinstance(body, list) else replies[0])

    return ThreadingHTTPServer((host, port), Handler)
