#!/usr/bin/env python3
"""Keep the live preset file from going stale (decision #83).

`$NOVAK_HOME/registry/openwebui.yaml` was copied from the repository once, on the first run, and never again.
New tools and presets in the repository then never reached Open WebUI, while `novak owui drift` reported a
match, because it compares Open WebUI with the live copy.

This records the repository version each live copy came from (`.openwebui.yaml.seed`, beside it). With that:

  sync    (`novak up`) takes the repository's new version when the live file was never edited; when it was
          edited, leaves it alone and says so
  status  says the same without changing anything (`novak owui drift`)
  reset   takes the repository's version, keeping the old file as a timestamped backup (`novak owui reset`)
  keep    keeps the live file and stops the warning until the repository changes again (`novak owui keep`)

Exit status: 0 when the live file is current or deliberately different, 1 when it is out of date.
"""
import argparse
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
NAME = "openwebui.yaml"


def paths(env, repo: Path = REPO):
    live = Path(env.get("NOVAK_HOME") or Path.home() / ".novak") / "registry" / NAME
    return repo / "registry" / NAME, live, live.with_name(f".{NAME}.seed")


def state(template: Path, live: Path, seed: Path) -> str:
    """'missing', 'current', 'update' (unedited, safe to take), 'local' (edited, nothing new) or 'stale'."""
    if not live.is_file():
        return "missing"
    new, mine = template.read_bytes(), live.read_bytes()
    if mine == new:
        return "current"
    old = seed.read_bytes() if seed.is_file() else None
    if old == new:
        return "local"
    return "update" if old == mine else "stale"


def _write(path: Path, data: bytes):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _backup(live: Path, clock) -> Path:
    target = live.with_name(f"{live.name}.bak-{time.strftime('%Y%m%d-%H%M%S', time.localtime(clock()))}")
    _write(target, live.read_bytes())
    return target


STALE = ("registry/openwebui.yaml is OUT OF DATE: the repository's version has changed and this copy differs "
         "from it, so new tools or presets may be missing.\n"
         "  compare:       diff {live} {template}\n"
         "  take the new:  novak owui reset   (keeps a backup of yours)\n"
         "  keep yours:    novak owui keep    (after copying over what you want)")


def run(command: str, template: Path, live: Path, seed: Path, out=print, clock=time.time) -> int:
    if not template.is_file():
        out(f"no {template}")
        return 1
    now = state(template, live, seed)
    if command == "keep":
        if now == "missing":
            out(f"no {live} to keep")
            return 1
        _write(seed, template.read_bytes())
        out("keeping the live registry/openwebui.yaml")
        return 0
    if command == "reset":
        if now not in ("missing", "current"):
            out(f"old file kept as {_backup(live, clock)}")
        _write(live, template.read_bytes())
        _write(seed, template.read_bytes())
        out("registry/openwebui.yaml is now the repository's version: run `novak owui apply`")
        return 0
    if now == "stale":
        out(STALE.format(live=live, template=template))
        return 1
    if command == "sync":
        if now == "update":
            _backup(live, clock)
        if now in ("missing", "update"):
            _write(live, template.read_bytes())
            out("registry/openwebui.yaml updated to the repository's version")
        if now != "local":
            _write(seed, template.read_bytes())
        return 0
    if now in ("missing", "update"):
        out("registry/openwebui.yaml is behind the repository (never edited here): `novak up` will update it")
        return 1
    return 0


def main(argv=None, env=os.environ, out=print, repo: Path = REPO) -> int:
    ap = argparse.ArgumentParser(description="Keep the live Open WebUI preset file from going stale")
    ap.add_argument("command", choices=("sync", "status", "reset", "keep"))
    return run(ap.parse_args(argv).command, *paths(env, repo), out=out)


if __name__ == "__main__":
    sys.exit(main())
