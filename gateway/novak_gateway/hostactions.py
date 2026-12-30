"""Things the console may ask the host to do, from a short fixed list (decision #105).

The gateway and the console never get Docker. An approved request is written as a small JSON file in the
outbox folder; a helper on the host (`novak actions watch`) reads it, checks it again against its own copy of
this list, does it, and writes a result file next to it. This module is the gateway's half: it checks a
request, writes the file once the person has said yes, and lists what happened for the console.

A request is trusted only as far as the change key goes, and only for people named in gateway.yaml
`admin.host_actions.people`. Without that setting every host action is refused.
"""
import json
import os
import re
import secrets
import time
from pathlib import Path

PLATFORM_RE = re.compile(r"^[a-z][a-z_]{1,29}$")
TOOLSET_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,39}$")
CLIENTS = ("hermes",)
KEEP = 40                      # requests listed to the console


class HostActionError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def _client_toolset(params):
    client, platform, toolset = str(params.get("client", "")), str(params.get("platform", "")), str(params.get("toolset", ""))
    enabled = params.get("enabled")
    if client not in CLIENTS or not PLATFORM_RE.match(platform) or not TOOLSET_RE.match(toolset) or not isinstance(enabled, bool):
        raise HostActionError(400, "not a toolset change")
    verb = "Turn on" if enabled else "Turn off"
    return ({"client": client, "platform": platform, "toolset": toolset, "enabled": enabled}, True,
            f"{verb} {toolset} in {client}", f"{verb} the {toolset} toolset for {client} ({platform})? It can be switched back.")


def _apply_registry(params):
    return {}, True, "Apply the registry", "Run novak up on the host so the running stack matches the registry files?"


def _clients_report(params):
    return {}, False, "Refresh the clients report", ""


ACTIONS = {"client_toolset": _client_toolset, "apply_registry": _apply_registry, "clients_report": _clients_report}


class HostActions:
    def __init__(self, gw, outbox=None, clock=time.time):
        self.gw, self.clock = gw, clock
        self.outbox = Path(outbox or os.environ.get("GATEWAY_OUTBOX", "/outbox"))

    def allowed(self, person_name: str) -> bool:
        cfg = (self.gw.dir.settings.get("admin") or {}).get("host_actions") or {}
        return person_name in (cfg.get("people") or [])

    def check(self, person_name: str, action: str, params: dict):
        """(params, needs_approval, title, summary), or HostActionError."""
        if not self.allowed(person_name):
            raise HostActionError(403, "host actions are not enabled for this person")
        return ACTIONS[action](params or {})

    def queue(self, person_name: str, action: str, params: dict) -> str:
        """After the yes. Written whole, so the helper never reads half a file."""
        rid = f"{int(self.clock())}-{secrets.token_hex(4)}"
        self.outbox.mkdir(parents=True, exist_ok=True)
        tmp = self.outbox / f".{rid}.tmp"
        tmp.write_text(json.dumps({"id": rid, "action": action, "params": params, "person": person_name,
                                   "at": int(self.clock()), "via": "console"}))
        tmp.replace(self.outbox / f"{rid}.json")
        return rid

    def recent(self) -> list:
        """What was asked and how it went, newest first. Parameters are the checked ones, never free text."""
        out = []
        try:
            files = sorted(self.outbox.glob("*.json"), reverse=True)
        except OSError:
            return out
        for path in files:
            if path.name.endswith(".result.json"):
                continue
            try:
                req = json.loads(path.read_text())
                result_path = path.with_name(path.name[:-5] + ".result.json")
                res = json.loads(result_path.read_text()) if result_path.exists() else None
            except (OSError, ValueError):
                continue
            out.append({"id": str(req.get("id", ""))[:40], "action": str(req.get("action", ""))[:40],
                        "params": req.get("params") if isinstance(req.get("params"), dict) else {},
                        "person": str(req.get("person", ""))[:40], "at": req.get("at"),
                        "status": (res or {}).get("status", "waiting for the host"),
                        "message": str((res or {}).get("message", ""))[:300], "done_at": (res or {}).get("at")})
            if len(out) >= KEEP:
                break
        return out
