#!/usr/bin/env python3
"""
Whether the stack is up, for the console's Overview page (decision #108).

Reads `docker ps` for the project's containers, compares setting and server names with the repo (drift, names only) and writes one JSON file ($NOVAK_HOME/status/overview.json) the
gateway passes on. It only reads: names, state, health, how long it has been running and the image's short
name. No environment, address, mount or label is copied, except the engine's model name and context size (settings it was started with). `novak actions watch` refreshes it every minute.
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

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,60}$")


def _short_image(image: str) -> str:
    """`ghcr.io/org/name@sha256:...` -> `name`; a tag is kept: `name:1.2`."""
    base = image.split("@")[0].rsplit("/", 1)[-1]
    return base[:60]


def parse_ps(text: str, project: str) -> list[dict]:
    """`docker ps -a --format json` lines to the few fields shown. Anything not in this project is skipped."""
    out = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        name = str(row.get("Names", ""))
        if not name.startswith(project + "-") or not NAME_RE.match(name):
            continue
        status = str(row.get("Status", ""))
        health = "healthy" if "(healthy)" in status else "unhealthy" if "(unhealthy)" in status else "starting" if "(health: starting)" in status else ""
        state = str(row.get("State", "")).lower()
        out.append({"name": name[len(project) + 1:], "state": state if state in ("running", "exited", "restarting", "paused", "created", "dead") else "unknown",
                    "health": health, "up": status[:40], "image": _short_image(str(row.get("Image", "")))})
    return sorted(out, key=lambda r: r["name"])


KEY_RE = re.compile(r"^([A-Z_][A-Z0-9_]*)=", re.M)
OFFERED_RE = re.compile(r"^# ?([A-Z][A-Z0-9_]*)=", re.M)  # offered in .env.example but commented out
NAME_LINE_RE = re.compile(r"^  - name: ([a-z0-9-]+)\s*$", re.M)


def _read(path: Path) -> str:
    try:
        return path.read_text()
    except OSError:
        return ""


def drift(repo: Path, home: Path) -> dict:
    """Where this deployment differs from the repo, by names only (the file-comparing part of `novak drift`).
    No value is read into the result, so nothing secret can reach the report."""
    example, env = _read(repo / ".env.example"), _read(home / ".env")
    have = set(KEY_RE.findall(env)) | set(KEY_RE.findall(_read(home / "secrets.env")))
    wanted = set(KEY_RE.findall(example))
    src, dep = _read(repo / "registry" / "mcp-servers.yaml"), _read(home / "registry" / "mcp-servers.yaml")
    out = {"checked": bool(example and env)}
    out["settings_added"] = sorted(wanted - have)[:60] if out["checked"] else []
    known = wanted | set(OFFERED_RE.findall(example))
    out["settings_gone"] = sorted(set(KEY_RE.findall(env)) - known)[:60] if out["checked"] else []
    out["servers_added"] = sorted(set(NAME_LINE_RE.findall(src)) - set(NAME_LINE_RE.findall(dep)))[:60] if src and dep else []
    out["servers_gone"] = sorted(set(NAME_LINE_RE.findall(dep)) - set(NAME_LINE_RE.findall(src)))[:60] if src and dep else []
    return out


def persona_drift(project: str, run=subprocess.run) -> int | None:
    """How many PERSONA_DRIFT warnings the router logged in 24 hours (decision #38), or None if it cannot be read."""
    try:
        r = run(["docker", "logs", "--since", "24h", f"{project}-router"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    return ((r.stdout or "") + (getattr(r, "stderr", "") or "")).count("PERSONA_DRIFT")


STORAGE_PLACES = (("novak", "NOVAK_HOME"), ("hermes", "HERMES_DATA_DIR"), ("keyhole", "KEYHOLE_DATA_DIR"),
                  ("models", "KEYHOLE_MODELS_DIR"), ("hindsight", "HINDSIGHT_DATA_DIR"), ("open-webui", "OWUI_DATA_DIR"))


def _mount_name(path: Path) -> str:
    """The folder name of the mount a path sits on (snapcache for /mnt/snapcache/...), never the path itself."""
    p = path.resolve()
    while not os.path.ismount(p) and p != p.parent:
        p = p.parent
    return p.name or "root"


def storage(env, home: Path) -> list[dict]:
    """How full each disk is that holds Novak's folders, and which of them. Sizes and the mount's name only."""
    disks: dict[int, dict] = {}
    for label, var in STORAGE_PLACES:
        raw = str(home) if var == "NOVAK_HOME" else env.get(var)
        if not raw or not Path(raw).exists():
            continue
        try:
            path = Path(raw)
            dev = path.stat().st_dev
            use = shutil.disk_usage(path)
        except OSError:
            continue
        d = disks.setdefault(dev, {"disk": _mount_name(path), "used": use.used, "total": use.total, "holds": []})
        d["holds"].append(label)
    return sorted(disks.values(), key=lambda d: d["disk"])


def engine(env, services: list[dict]) -> dict | None:
    """Which inference engine runs and what it was started to serve. Keyhole serves one model at a time and answers to
    whatever name a client gives, so this is the setting it was started with, not something asked of the engine
    (that would need a client key). Names and a number only."""
    up = {s["name"]: s for s in services}
    for service, label in (("keyhole-engine", "Keyhole"), ("llamacpp", "llama.cpp"), ("ollama", "Ollama")):
        row = up.get(service)
        if row:
            break
    else:
        return None
    out = {"name": label, "state": row["state"], "health": row["health"], "up": row["up"]}
    if service == "keyhole-engine":
        model = (env.get("KEYHOLE_MODEL") or "qwen4-35b-q4km").strip()
        ctx = str(env.get("KEYHOLE_CTX") or "65536").strip()
        out["model"] = model[:60] if NAME_RE.match(model[:60]) else ""
        out["ctx"] = int(ctx) if ctx.isdigit() else None
    return out


def collect(env, run=subprocess.run, clock=time.time) -> dict:
    project = env.get("COMPOSE_PROJECT_NAME") or "novak"
    problems = []
    try:
        r = run(["docker", "ps", "-a", "--format", "{{json .}}"], capture_output=True, text=True, timeout=30)
        rows = parse_ps(r.stdout or "", project) if r.returncode == 0 else []
        if r.returncode != 0:
            problems.append("docker ps failed")
    except (OSError, subprocess.SubprocessError):
        rows = []
        problems.append("docker ps did not run")
    bad = [r["name"] for r in rows if r["state"] != "running" or r["health"] == "unhealthy"]
    home = Path(env.get("NOVAK_HOME") or Path.home() / ".novak")
    repo = Path(__file__).resolve().parent.parent
    return {"at": int(clock()), "project": project, "services": rows, "not_ok": bad, "problems": problems,
            "storage": storage(env, home), "engine": engine(env, rows), "drift": {**drift(repo, home), "persona_warnings": persona_drift(project, run)}}


def write(report: dict, home: Path) -> Path:
    path = home / "status" / "overview.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, indent=1, sort_keys=True))
    tmp.replace(path)
    path.chmod(0o644)
    return path


def main(argv=None, env=None, run=subprocess.run) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--stdout", action="store_true")
    args = ap.parse_args(argv)
    env = os.environ if env is None else env
    report = collect(env, run)
    if args.stdout:
        print(json.dumps(report, indent=1, sort_keys=True))
        return 0
    path = write(report, Path(env.get("NOVAK_HOME") or Path.home() / ".novak"))
    print(f"{path}: {len(report['services'])} services, {len(report['not_ok'])} not ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
