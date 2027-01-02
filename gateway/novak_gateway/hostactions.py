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


KEY_ID_RE = re.compile(r"^k-[0-9a-f]{8}$")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _revoke_key(params, gw):
    kid = str(params.get("id", ""))
    key = next((k for k in gw.dir.keys if k.id == kid), None) if KEY_ID_RE.match(kid) else None
    if not key or key.revoked:
        raise HostActionError(400, "not a key that can be revoked")
    what = key.label or kid
    return ({"id": kid}, True, f"Revoke the key {what}",
            f"Turn off {what} (role {key.role}, {key.person})? The app that uses it stops working from its next request. Make a new key to undo.")


def _entry_access(params, gw):
    who, entry, grant = str(params.get("who", "")), str(params.get("entry", "")), params.get("grant")
    if not (NAME_RE.match(who) and who in gw.dir.people and NAME_RE.match(entry) and entry in gw.dir.entries and isinstance(grant, bool)):
        raise HostActionError(400, "not an access change")
    has = entry in gw.dir.people[who].entries
    if grant == has:
        raise HostActionError(400, f"{who} {'already has' if has else 'does not have'} {entry}")
    verb = "Give" if grant else "Take"
    return ({"who": who, "entry": entry, "grant": grant}, True, f"{verb} {entry} {'to' if grant else 'from'} {who}",
            f"{verb} {who} {'access to' if grant else 'away from'} {entry}? It can be changed back.")


URL_RE = re.compile(r"^https?://[A-Za-z0-9.-]{1,120}(:[0-9]{1,5})?(/[A-Za-z0-9._~%/-]{0,100})?$")
# What the console may add, and what each is called. Anything else (a container, a URL with a secret in it) is `novak add` on the host.
ACCOUNT_KINDS = {"outline": "Outline", "tududi": "Tududi"}


def _plain(params, field):
    """An optional short line of plain text (a friendly name, an organisation), or ''."""
    v = params.get(field, "")
    if not isinstance(v, str):
        raise HostActionError(400, f"{field} is text")
    v = " ".join(v.split())
    if len(v) > 60 or not all(c.isprintable() for c in v):
        raise HostActionError(400, f"{field} is plain text of at most 60 characters")
    return v


def _add_entry(params, gw):
    """A new memory bank, or one person's account on a server of a service the gateway already knows how to reach.
    Only names and an address travel: the credential is set on the host afterwards, never through the console."""
    kind = str(params.get("kind", ""))
    if kind == "hindsight":
        bank, voice = str(params.get("bank", "")), params.get("voice_safe", False)
        if set(params) - {"kind", "bank", "voice_safe"} or not NAME_RE.match(bank) or len(bank) > 40 or not isinstance(voice, bool):
            raise HostActionError(400, "not a memory bank")
        if f"hindsight-{bank}" in gw.dir.entries:
            raise HostActionError(400, f"hindsight-{bank} already exists")
        return ({"kind": kind, "bank": bank, "voice_safe": voice}, True, f"Add a memory bank: {bank}",
                f"Add the memory bank {bank} to the registry? It is recorded as elevated risk and your yes records you as accepting it. "
                "Nothing uses it until the registry is applied. It can be turned off again.")
    if kind not in ACCOUNT_KINDS:
        raise HostActionError(400, "not something the console can add")
    user, inst = str(params.get("user", "")), str(params.get("instance", ""))
    if set(params) - {"kind", "user", "instance", "url", "instance_name", "org"} or user not in gw.dir.people or not NAME_RE.match(inst) or len(inst) > 30:
        raise HostActionError(400, "not an account")
    name = f"{kind}-{inst}-{user}"
    if name in gw.dir.entries:
        raise HostActionError(400, f"{name} already exists")
    known = any(e.service == kind and e.instance == inst for e in gw.dir.entries.values())
    out = {"kind": kind, "user": user, "instance": inst}
    if not known:                                   # a server the registry has not seen: it needs an address, and may be named
        url = params.get("url", "")
        if not isinstance(url, str) or not URL_RE.match(url):
            raise HostActionError(400, "a new server needs its address (https://host/path)")
        out["url"] = url
        for f in ("instance_name", "org"):
            if _plain(params, f):
                out[f] = _plain(params, f)
    label = ACCOUNT_KINDS[kind]
    where = f"instance {inst}" + (f" ({out['instance_name']})" if out.get("instance_name") else "") + ("" if known else ", a new server")
    return (out, True, f"Add {user}'s {label} account",
            f"Add {user}'s {label} account on {where} to the registry as {name}? It reaches nothing until its credential is set on the host "
            "and the registry is applied. It can be turned off again.")


def _entry_enabled(params, gw):
    """Switch a registry entry on or off. Off is refused while anyone still has it, so no person is left holding an entry the gateway
    no longer knows (it would be reported as a problem and reach nothing)."""
    entry, enable = str(params.get("entry", "")), params.get("enabled")
    if set(params) - {"entry", "enabled"} or not NAME_RE.match(entry) or not isinstance(enable, bool):
        raise HostActionError(400, "not a switch")
    on = entry in gw.dir.entries
    if not on and not any(d["name"] == entry for d in gw.dir.disabled):
        raise HostActionError(400, "no such entry")
    if enable == on:
        raise HostActionError(400, f"{entry} is already {'on' if on else 'off'}")
    if not enable:
        holders = sorted([p.name for p in gw.dir.people.values() if entry in p.entries] + (["the household"] if entry in gw.dir.household_entries else []))
        if holders:
            raise HostActionError(409, f"{', '.join(holders)} still {'has' if len(holders) == 1 else 'have'} {entry}: take it away first")
    verb = "Turn on" if enable else "Turn off"
    return ({"entry": entry, "enabled": enable}, True, f"{verb} {entry}",
            f"{verb} {entry}? The stack is applied (novak up) afterwards, so the gateway restarts for a moment. It can be switched back.")


ACTIONS = {"revoke_key": _revoke_key, "entry_access": _entry_access, "client_toolset": _client_toolset, "apply_registry": _apply_registry,
           "clients_report": _clients_report, "add_entry": _add_entry, "entry_enabled": _entry_enabled}

NEEDS_GATEWAY = (_revoke_key, _entry_access, _add_entry, _entry_enabled)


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
        fn = ACTIONS[action]
        return fn(params or {}, self.gw) if fn in NEEDS_GATEWAY else fn(params or {})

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
