#!/usr/bin/env python3
"""
The host's half of the console's write path (decision #105).

The console asks the gateway, the person says yes on their phone, and the gateway writes one small JSON
file into `$NOVAK_HOME/outbox`. This reads those files and does what they ask, from a fixed list, then writes
`<id>.result.json` beside the request. It trusts nothing in the file beyond its own checks: the gateway is a
container, so a file in this folder is a request, not an order. Every parameter is checked again here, a
request older than an hour is refused, and an action that is not on this list is refused.

    host_actions.py --once      handle what is waiting, then stop
    host_actions.py --watch     keep doing that every few seconds (what `novak actions watch` runs)

Actions:
  client_toolset   switch one Hermes toolset on or off on one platform. The config is copied first, the change
                   is read back, and the copy is put back if the read-back disagrees.
  apply_registry   `novak up`, so the running stack matches the registry files.
  clients_report   refresh the report the console's Clients page shows.
  entry_enabled    switch a registry entry on or off (`instances.py enable|disable`), then `novak up`. If `novak up`
                   fails the registry is put back as it was.
  add_entry        `instances.py add` with answers the gateway already checked (a memory bank, or a person's
                   Outline/Tududi account). Only the registry entry is made: the credential is set by hand on the host.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import clients_report  # noqa: E402
import overview_report  # noqa: E402

PLATFORM_RE = re.compile(r"^[a-z][a-z_]{1,29}$")
TOOLSET_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,39}$")
MAX_AGE_S = 3600
MAX_FILE = 8192


class ActionError(Exception):
    pass


def _check_toolset(p: dict) -> dict:
    if set(p) != {"client", "platform", "toolset", "enabled"} or p["client"] != "hermes" \
            or not PLATFORM_RE.match(str(p["platform"])) or not TOOLSET_RE.match(str(p["toolset"])) \
            or not isinstance(p["enabled"], bool):
        raise ActionError("not a toolset change")
    return p


def _check_revoke(p: dict) -> dict:
    if set(p) != {"id"} or not re.fullmatch(r"k-[0-9a-f]{8}", str(p["id"])):
        raise ActionError("not a key")
    return p


def _check_access(p: dict) -> dict:
    if set(p) != {"who", "entry", "grant"} or not isinstance(p["grant"], bool) \
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,60}", str(p["who"])) \
            or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,60}", str(p["entry"])):
        raise ActionError("not an access change")
    return p


NAME = r"[a-z0-9][a-z0-9-]{0,40}"
URL = r"https?://[A-Za-z0-9.-]{1,120}(:[0-9]{1,5})?(/[A-Za-z0-9._~%/-]{0,100})?"


def _plain(p: dict, field: str) -> str:
    v = p.get(field, "")
    if not isinstance(v, str) or len(v) > 60 or not all(c.isprintable() for c in v):
        raise ActionError(f"{field} is plain text of at most 60 characters")
    return " ".join(v.split())


def _check_add(p: dict) -> dict:
    kind = p.get("kind")
    if kind == "hindsight":
        if set(p) - {"kind", "bank", "voice_safe"} or not re.fullmatch(NAME, str(p.get("bank", ""))) or not isinstance(p.get("voice_safe", False), bool):
            raise ActionError("not a memory bank")
        return {"kind": kind, "bank": p["bank"], "voice_safe": p.get("voice_safe", False)}
    if kind in ("outline", "tududi"):
        if set(p) - {"kind", "user", "instance", "url", "instance_name", "org"} \
                or not re.fullmatch(NAME, str(p.get("user", ""))) or not re.fullmatch(NAME, str(p.get("instance", ""))):
            raise ActionError("not an account")
        out = {"kind": kind, "user": p["user"], "instance": p["instance"]}
        if "url" in p:
            if not re.fullmatch(URL, str(p["url"])):
                raise ActionError("not an address")
            out["url"] = p["url"]
        for f in ("instance_name", "org"):
            if f in p and _plain(p, f):
                out[f] = _plain(p, f)
        return out
    raise ActionError("not something this host adds")


def _check_switch(p: dict) -> dict:
    if set(p) != {"entry", "enabled"} or not re.fullmatch(NAME, str(p["entry"])) or not isinstance(p["enabled"], bool):
        raise ActionError("not a switch")
    return p


def _takes_none(p: dict) -> dict:
    if p:
        raise ActionError("takes no parameters")
    return {}


ALLOWED = {"client_toolset": _check_toolset, "revoke_key": _check_revoke, "entry_access": _check_access, "apply_registry": _takes_none, "clients_report": _takes_none, "add_entry": _check_add, "entry_enabled": _check_switch}


class Host:
    """What the actions touch. Tests replace this with a fake."""

    def __init__(self, env, run=subprocess.run, clock=time.time):
        self.env, self._run, self.clock = env, run, clock
        self.home = Path(env.get("NOVAK_HOME") or Path.home() / ".novak")
        self.container = env.get("HERMES_CONTAINER_NAME") or "novak-hermes"
        self.data = Path(env.get("HERMES_DATA_DIR") or "/mnt/user/appdata/hermes-agent")

    def hermes(self, *args, timeout=120) -> str:
        r = self._run(["docker", "exec", "-e", "HERMES_HOME=/opt/data", self.container, "hermes", *args],
                      capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            raise ActionError(f"hermes {' '.join(args[:3])} failed: {((r.stdout or '') + (r.stderr or '')).strip()[-200:]}")
        return r.stdout or ""

    def backup(self) -> Path:
        src = self.data / "config.yaml"
        dst = self.data / f"config.yaml.bak-konzol-{int(self.clock())}"
        shutil.copy2(src, dst)
        return dst

    def restore(self, path: Path) -> None:
        shutil.copy2(path, self.data / "config.yaml")

    def novak_up(self) -> str:
        r = self._run(["novak", "up"], capture_output=True, text=True, timeout=1500,
                      env={**os.environ, "NOVAK_HOME": str(self.home)})
        text = ((r.stdout or "") + (r.stderr or "")).strip()
        if r.returncode != 0:
            raise ActionError("novak up failed: " + text[-300:])
        return text[-200:]

    def script(self, name: str, *args) -> str:
        """One of the reconciler's own scripts, with a fixed argument list (no shell)."""
        r = self._run([sys.executable, str(Path(__file__).resolve().parent / name), *args], capture_output=True, text=True,
                      timeout=60, env={**os.environ, **{k: v for k, v in self.env.items() if isinstance(v, str)}, "NOVAK_HOME": str(self.home)})
        text = ((r.stdout or "") + (r.stderr or "")).strip()
        if r.returncode != 0:
            raise ActionError(f"{name} {args[0]} failed: {text[-200:]}")
        return text[-200:]

    def instances(self, *args) -> tuple:
        """reconciler/instances.py with a fixed argument list (no shell, no prompts). (stdout, stderr), or ActionError."""
        r = self._run([sys.executable, str(Path(__file__).resolve().parent / "instances.py"), *args], capture_output=True, text=True,
                      timeout=120, stdin=subprocess.DEVNULL,
                      env={**os.environ, **{k: v for k, v in self.env.items() if isinstance(v, str)}, "NOVAK_HOME": str(self.home)})
        if r.returncode != 0:
            raise ActionError(f"instances.py {args[0]} failed: {((r.stderr or '') + (r.stdout or '')).strip()[-250:]}")
        return r.stdout or "", r.stderr or ""

    def registry_file(self) -> Path:
        return self.home / "registry" / "mcp-servers.yaml"

    def report(self) -> str:
        env = dict(self.env)
        rc = clients_report.main([], env, self._run)
        if rc != 0:
            raise ActionError("the clients report failed")
        overview_report.write(overview_report.collect(env, self._run), self.home)
        return "report refreshed"


def do_toolset(host: Host, p: dict) -> str:
    verb = "enable" if p["enabled"] else "disable"
    backup = host.backup()
    try:
        host.hermes("tools", verb, "--platform", p["platform"], p["toolset"])
        rows = clients_report.parse_tools(host.hermes("tools", "list", "--platform", p["platform"]))
        now = {r["name"]: r["enabled"] for r in rows}
        if now.get(p["toolset"]) is not p["enabled"]:
            raise ActionError(f"read back: {p['toolset']} is not {'on' if p['enabled'] else 'off'} after the change")
    except Exception:
        host.restore(backup)
        raise
    try:
        host.report()
    except ActionError:
        pass                                   # the change is made; the report catches up at the next refresh
    return f"{p['toolset']} is now {'on' if p['enabled'] else 'off'} for {p['platform']} (new sessions; config copied to {backup.name})"


def do_add(host: Host, p: dict, person: str) -> str:
    """Add the registry entry. The credential is never handled here: the result says which variable to set by hand."""
    if p["kind"] == "hindsight":
        name, user = f"hindsight-{p['bank']}", ""
        sets = {"bank": p["bank"], "voice_safe": "y" if p["voice_safe"] else "n"}
    else:
        name, user = f"{p['kind']}-{p['instance']}-{p['user']}", p["user"]
        sets = {k: p[k] for k in ("user", "instance", "url", "instance_name", "org") if k in p}
    args = ["add", "--kind", p["kind"], "--yes", "--accepted-by", person]
    for k, v in sets.items():
        args += ["--set", f"{k}={v}"]
    out, _ = host.instances(*args)
    secrets = next((l[len("SECRETS:"):].split() for l in out.splitlines() if l.startswith("SECRETS:")), [])
    steps = [f"novak secret set {v}" for v in secrets] + ([f"novak person attach {user} {name}"] if user else [])
    return f"Added {name} to the registry. Next, on the host: " + ("; ".join(steps) + "; " if steps else "") + "then apply the registry."


def do_switch(host: Host, p: dict) -> str:
    """Edit the entry's `enabled:` line, then apply. The registry file is copied first and put back if applying fails, so the
    file keeps matching the running stack."""
    word = "on" if p["enabled"] else "off"
    path = host.registry_file()
    before = path.read_bytes()
    host.instances("enable" if p["enabled"] else "disable", p["entry"])
    try:
        host.novak_up()
    except ActionError as exc:
        path.write_bytes(before)
        raise ActionError(f"{p['entry']} was not switched {word}: {exc}")
    try:
        host.report()
    except ActionError:
        pass
    return f"{p['entry']} is now {word} and the registry is applied"


def handle(host: Host, req: dict) -> str:
    action = req.get("action")
    check = ALLOWED.get(action)
    if not check:
        raise ActionError("not an action this host does")
    params = check(req.get("params") if isinstance(req.get("params"), dict) else {})
    if host.clock() - float(req.get("at") or 0) > MAX_AGE_S:
        raise ActionError("too old: ask again")
    if action == "client_toolset":
        return do_toolset(host, params)
    if action == "revoke_key":
        return host.script("keys.py", "revoke", params["id"])
    if action == "entry_access":
        return host.script("people.py", "attach" if params["grant"] else "detach", params["who"], params["entry"])
    if action == "add_entry":
        person = str(req.get("person", ""))
        if not re.fullmatch(NAME, person):
            raise ActionError("no person named")
        return do_add(host, params, person)
    if action == "entry_enabled":
        return do_switch(host, params)
    if action == "apply_registry":
        return host.novak_up()
    return host.report()


def run_once(host: Host, outbox: Path) -> int:
    """Handle every request without a result. Returns how many were handled."""
    n = 0
    for path in sorted(outbox.glob("*.json")):
        if path.name.endswith(".result.json"):
            continue
        result = path.with_name(path.name[:-5] + ".result.json")
        if result.exists():
            continue
        claim = path.with_name(path.name[:-5] + ".claim")
        try:                                   # one runner per request, even if `run` is used beside `watch`
            os.close(os.open(claim, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        except FileExistsError:
            continue
        try:
            if path.stat().st_size > MAX_FILE:
                raise ActionError("request too large")
            req = json.loads(path.read_text())
            if not isinstance(req, dict) or not re.fullmatch(r"[0-9]+-[0-9a-f]{8}", str(req.get("id", ""))) \
                    or path.name != f"{req['id']}.json":
                raise ActionError("malformed request")
            status, message = "done", handle(host, req)
        except (ActionError, ValueError, OSError, subprocess.SubprocessError) as exc:
            status, message = "failed", str(exc)[:300]
        result.write_text(json.dumps({"status": status, "message": message, "at": int(host.clock())}))
        n += 1
    return n


def main(argv=None, env=None, run=subprocess.run) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--watch", action="store_true")
    ap.add_argument("--interval", type=float, default=5.0)
    args = ap.parse_args(argv)
    env = os.environ if env is None else env
    host = Host(env, run)
    outbox = host.home / "outbox"
    outbox.mkdir(parents=True, exist_ok=True)
    if not args.watch:
        print(f"{run_once(host, outbox)} handled")
        return 0
    last = 0.0
    while True:                                  # a bad request must not stop the helper
        try:
            run_once(host, outbox)
            if time.time() - last >= 60:         # the Overview page's health, once a minute (decision #108)
                last = time.time()
                overview_report.write(overview_report.collect(env, run), host.home)
        except Exception as exc:                 # noqa: BLE001
            print(f"error: {exc}", file=sys.stderr, flush=True)
        time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())
