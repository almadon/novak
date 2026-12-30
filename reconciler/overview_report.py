#!/usr/bin/env python3
"""
Whether the stack is up, for the console's Overview page (decision #108).

Reads `docker ps` for the project's containers and writes one JSON file ($NOVAK_HOME/status/overview.json) the
gateway passes on. It only reads: names, state, health, how long it has been running and the image's short
name. No environment, address, mount or label is copied. `novak actions watch` refreshes it every minute.
"""
import argparse
import json
import os
import re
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
    return {"at": int(clock()), "project": project, "services": rows, "not_ok": bad, "problems": problems}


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
