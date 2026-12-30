#!/usr/bin/env python3
"""
Applies registry/hermes.yaml to Hermes Agent: the declared settings, checked and set safely.

Hermes keeps its settings in its own data folder (config.yaml, small JSON files beside it), and they get edited
by hand, by its web UI and by tools. This makes the declared ones match a file in the registry, and reports where
they differ.

Same invariants as the other appliers:
  * Fail closed: a validation error aborts before anything is changed.
  * Secrets are never in the file. A key is named by its variable (`key_env`), or written as `$${NAME}`, which
    Hermes itself fills in from its own .env; a value that looks like a secret is refused.
  * Only what the file names is touched. Everything else in Hermes' config keeps its value and its comments:
    values are written with Hermes' own `hermes config set`, which keeps the file's comments.
  * Idempotent. A second run changes nothing and says so.

Safe apply: before it changes anything it copies the files it will touch to novak-backups/<time>/ in Hermes' data
folder. After the changes it reads every value back, runs `hermes config check`, restarts Hermes if something
changed and waits until it is up. If any of that fails it puts the copies back, restarts Hermes again and says
so. `--rollback` puts back the newest copy (or a named one) on demand.

Usage:
    hermes_apply.py                 show what differs, change nothing (same as `drift`)
    hermes_apply.py --apply         make Hermes match, safely
    hermes_apply.py --rollback [NAME]
    hermes_apply.py --backups       list the copies
Exit status of the default mode is 1 when Hermes differs from the file.

Environment: NOVAK_HOME, HERMES_DATA_DIR (the data folder on this host), HERMES_CONTAINER_NAME, and any variable a
value names with ${NAME} or ${NAME:-default}.

Requires PyYAML:  pip3 install --user pyyaml
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.exit("PyYAML is required:  pip3 install --user pyyaml")

KEEP_BACKUPS = 10
SECRETISH = re.compile(r"(api_?key|token|secret|password|passwd)$", re.I)
KEY_RE = re.compile(r"^[A-Za-z0-9_\-]+(\.[A-Za-z0-9_\-]+)*$")
VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-([^}]*))?\}")
ESCAPED = "\x00DOLLAR\x00"
IN_CONTAINER = "/opt/data"


class ConfigError(Exception):
    pass


class ApplyError(Exception):
    pass


# --- the file ---------------------------------------------------------------------------------------------
def load_config(path: Path) -> dict:
    if not path.exists():
        raise ConfigError(f"{path} does not exist: `novak hermes init` makes it from the repo's template")
    raw = (yaml.safe_load(path.read_text()) or {}).get("hermes")
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: expected a top-level `hermes:` mapping")
    profiles = raw.get("profiles")
    if not isinstance(profiles, dict) or not profiles:
        raise ConfigError(f"{path}: `profiles:` must name at least one profile (`default` is the main one)")
    restart = raw.get("restart", "when-changed")
    if restart not in ("when-changed", "never"):
        raise ConfigError("restart: must be when-changed or never")
    out = {"container": raw.get("container") or "", "data_dir": raw.get("data_dir") or "",
           "restart": restart, "profiles": {}}
    for name, spec in profiles.items():
        if not re.fullmatch(r"[a-z0-9][a-z0-9_\-]*", str(name)):
            raise ConfigError(f"profile name '{name}': use lowercase letters, digits, - and _")
        spec = spec or {}
        cfg = spec.get("config") or {}
        files = spec.get("files") or {}
        need = spec.get("env_required") or []
        if not isinstance(cfg, dict) or not isinstance(files, dict) or not isinstance(need, list):
            raise ConfigError(f"profile {name}: config and files are mappings, env_required is a list")
        for key, value in cfg.items():
            check_entry(f"profile {name}, config {key}", str(key), value)
        for rel, body in files.items():
            if rel.startswith("/") or ".." in Path(rel).parts or not rel.endswith(".json"):
                raise ConfigError(f"profile {name}, file {rel}: a .json path inside Hermes' data folder")
            if not isinstance(body, dict):
                raise ConfigError(f"profile {name}, file {rel}: a mapping of the keys to manage")
            for key, value in body.items():
                check_entry(f"profile {name}, file {rel}, {key}", str(key), value, dotted=False)
        out["profiles"][str(name)] = {"config": cfg, "files": files, "env_required": [str(n) for n in need]}
    return out


def check_entry(where: str, key: str, value, dotted: bool = True) -> None:
    if dotted and not KEY_RE.match(key):
        raise ConfigError(f"{where}: key names are dotted paths of letters, digits, - and _ (no dots inside a name)")
    if value is None:
        raise ConfigError(f"{where}: no value (to leave a setting alone, leave it out)")
    if isinstance(value, str):
        last = key.split(".")[-1]
        if SECRETISH.search(last) and value.strip() and "$${" not in value:
            raise ConfigError(f"{where}: looks like a secret written into the file. Name a variable instead "
                              f"(`key_env`), or write $${{NAME}} so Hermes fills it in from its own .env")
        try:
            plain = isinstance(yaml.safe_load(value), str) if value.strip() else True
        except yaml.YAMLError:
            plain = False
        if not plain:
            raise ConfigError(f"{where}: '{value}' would be read as a number, true/false or something else "
                              f"that is not plain text; choose text that cannot be mistaken for one")


def expand(value, env):
    """${NAME} and ${NAME:-default} become the variable's value; $${NAME} stays as the literal ${NAME}."""
    if isinstance(value, str):
        s = value.replace("$${", ESCAPED)

        def sub(m):
            got = env.get(m.group(1))
            if got not in (None, ""):
                return got
            if m.group(2) is not None:
                return m.group(2)
            raise ConfigError(f"${{{m.group(1)}}} is used in the file but is not set (and has no :-default)")
        return VAR_RE.sub(sub, s).replace(ESCAPED, "${")
    if isinstance(value, list):
        return [expand(v, env) for v in value]
    if isinstance(value, dict):
        return {k: expand(v, env) for k, v in value.items()}
    return value


# --- Hermes -----------------------------------------------------------------------------------------------
class Hermes:
    """The running Hermes and its data folder. Tests replace this with a fake."""

    def __init__(self, container: str, data_dir: Path, run=subprocess.run, sleep=time.sleep):
        self.container, self.data_dir, self._run, self._sleep = container, Path(data_dir), run, sleep

    def home(self, profile: str) -> Path:
        return self.data_dir if profile == "default" else self.data_dir / "profiles" / profile

    def _container_home(self, profile: str) -> str:
        return IN_CONTAINER if profile == "default" else f"{IN_CONTAINER}/profiles/{profile}"

    def read(self, profile: str) -> dict:
        path = self.home(profile) / "config.yaml"
        if not path.exists():
            raise ApplyError(f"{path} does not exist")
        return yaml.safe_load(path.read_text()) or {}

    def set(self, profile: str, key: str, value) -> str:
        arg = value if isinstance(value, str) else json.dumps(value)
        r = self._run(["docker", "exec", "-e", f"HERMES_HOME={self._container_home(profile)}", self.container,
                       "hermes", "config", "set", key, arg], capture_output=True, text=True, timeout=120)
        text = (r.stdout or "") + (r.stderr or "")
        if r.returncode != 0 or "cannot be read" in text:
            raise ApplyError(f"hermes config set {key} failed: {text.strip()[-300:]}")
        return text

    def check(self, profile: str) -> str:
        r = self._run(["docker", "exec", "-e", f"HERMES_HOME={self._container_home(profile)}", self.container,
                       "hermes", "config", "check"], capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            raise ApplyError(f"hermes config check failed: {((r.stdout or '') + (r.stderr or '')).strip()[-300:]}")
        return (r.stdout or "") + (r.stderr or "")

    def env_names(self) -> set:
        path = self.data_dir / ".env"
        if not path.exists():
            return set()
        return {ln.split("=", 1)[0].strip() for ln in path.read_text().splitlines()
                if "=" in ln and not ln.lstrip().startswith("#") and ln.split("=", 1)[1].strip()}

    def restart(self) -> None:
        r = self._run(["docker", "restart", self.container], capture_output=True, text=True, timeout=180)
        if r.returncode != 0:
            raise ApplyError(f"could not restart {self.container}: {(r.stderr or '').strip()[-200:]}")

    def wait_ready(self, seconds: int = 120) -> None:
        end = time.time() + seconds
        while True:
            r = self._run(["docker", "inspect", "--format", "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}",
                           self.container], capture_output=True, text=True, timeout=30)
            state = (r.stdout or "").split()
            if state and state[0] == "running" and (len(state) == 1 or state[1] in ("healthy", "none")):
                return
            if time.time() > end:
                raise ApplyError(f"{self.container} did not come back up within {seconds} s")
            self._sleep(3)


# --- diff -------------------------------------------------------------------------------------------------
MISSING = object()


def dotted_get(cfg: dict, key: str):
    node = cfg
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return MISSING
        node = node[part]
    return node


def short(value) -> str:
    text = "(not set)" if value is MISSING else json.dumps(value) if not isinstance(value, str) else value
    return text if len(text) <= 70 else text[:67] + "..."


def plan(spec: dict, hermes: Hermes, env, profile: str):
    """The changes that make this profile match: [(kind, where, key, have, want)]."""
    changes = []
    live = hermes.read(profile)
    for key, value in spec["config"].items():
        want = expand(value, env)
        have = dotted_get(live, key)
        if have is MISSING or have != want:
            changes.append(("config", "config.yaml", key, have, want))
    for rel, body in spec["files"].items():
        path = hermes.home(profile) / rel
        have_all = json.loads(path.read_text()) if path.exists() else {}
        for key, value in body.items():
            want = expand(value, env)
            have = have_all.get(key, MISSING)
            if have is MISSING or have != want:
                changes.append(("file", rel, key, have, want))
    return changes


# --- safe apply ---------------------------------------------------------------------------------------------
def backup_root(hermes: Hermes) -> Path:
    return hermes.data_dir / "novak-backups"


def snapshot(hermes: Hermes, cfg: dict, stamp: str) -> Path:
    dest = backup_root(hermes) / stamp
    manifest = []
    for profile, spec in cfg["profiles"].items():
        names = ["config.yaml"] + list(spec["files"])
        for rel in names:
            src = hermes.home(profile) / rel
            if src.exists():
                target = dest / profile / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, target)
                manifest.append({"profile": profile, "path": rel})
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "manifest.json").write_text(json.dumps(manifest))
    for old in sorted(p for p in backup_root(hermes).iterdir() if p.is_dir())[:-KEEP_BACKUPS]:
        shutil.rmtree(old, ignore_errors=True)
    return dest


def restore(hermes: Hermes, dest: Path) -> int:
    n = 0
    for item in json.loads((dest / "manifest.json").read_text()):
        src = dest / item["profile"] / item["path"]
        target = hermes.home(item["profile"]) / item["path"]
        if src.exists():
            data = src.read_bytes()
            target.write_bytes(data)                 # in place, so the file keeps its owner and mode
            n += 1
    return n


def write_json_key(path: Path, key: str, value) -> None:
    body = json.loads(path.read_text()) if path.exists() else {}
    body[key] = value
    path.write_text(json.dumps(body, indent=2) + "\n")


def apply_changes(hermes: Hermes, cfg: dict, env, out, restart: bool = True, stamp: str | None = None) -> int:
    """Returns the number of changes made. Raises ApplyError after putting everything back."""
    todo = {}
    for profile, spec in cfg["profiles"].items():
        todo[profile] = plan(spec, hermes, env, profile)
    total = sum(len(v) for v in todo.values())
    if not total:
        return 0
    stamp = stamp or time.strftime("%Y%m%dT%H%M%S")
    dest = snapshot(hermes, cfg, stamp)
    out(f"  copies of what will change are in novak-backups/{stamp}")
    try:
        for profile, changes in todo.items():
            for kind, where, key, have, want in changes:
                if kind == "config":
                    hermes.set(profile, key, want)
                else:
                    write_json_key(hermes.home(profile) / where, key, want)
        for profile, changes in todo.items():            # read every value back
            left = plan(cfg["profiles"][profile], hermes, env, profile)
            if left:
                k = left[0]
                raise ApplyError(f"after writing, {profile}: {k[2]} still reads {short(k[3])}, not {short(k[4])}")
            hermes.check(profile)
        if restart and cfg["restart"] == "when-changed":
            hermes.restart()
            hermes.wait_ready()
    except (ApplyError, OSError, ValueError) as exc:
        n = restore(hermes, dest)
        out(f"  FAILED: {exc}")
        out(f"  put back {n} file(s) from novak-backups/{stamp}")
        if restart and cfg["restart"] == "when-changed":
            try:
                hermes.restart()
                hermes.wait_ready()
                out("  Hermes restarted on the old settings")
            except ApplyError as again:
                out(f"  Hermes did not restart cleanly on the old settings either: {again}")
        raise ApplyError(f"the change was undone: {exc}") from exc
    return total


def list_backups(hermes: Hermes) -> list:
    root = backup_root(hermes)
    return sorted(p.name for p in root.iterdir() if p.is_dir()) if root.exists() else []


def rollback(hermes: Hermes, cfg: dict, name: str | None, out, restart: bool = True) -> None:
    names = list_backups(hermes)
    if not names:
        raise ApplyError("there are no copies to put back")
    name = name or names[-1]
    if name not in names:
        raise ApplyError(f"no copy named {name}; `--backups` lists them")
    n = restore(hermes, backup_root(hermes) / name)
    out(f"  put back {n} file(s) from novak-backups/{name}")
    if restart and cfg["restart"] == "when-changed":
        hermes.restart()
        hermes.wait_ready()
        out("  Hermes restarted")


SECRET_NAME = re.compile(r"(_KEY|_TOKEN|_SECRET|_PASSWORD)$")


def layered(env, home: Path) -> dict:
    """The settings in .env (never the secrets among them), under the process environment."""
    out = {}
    dotenv = home / ".env"
    if dotenv.exists():
        for line in dotenv.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
            if m and not SECRET_NAME.search(m.group(1)):
                out[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    out.update(env)
    return out


# --- command line -------------------------------------------------------------------------------------------
def run(cfg: dict, hermes: Hermes, env, apply: bool, out=print, restart: bool = True) -> int:
    differing = 0
    have_env = hermes.env_names()
    for profile, spec in cfg["profiles"].items():
        out(f"profile {profile}:")
        for name in spec["env_required"]:
            if name not in have_env:
                differing += 1
                out(f"  missing  {name} is not set in Hermes' .env (set it there; the file only names it)")
        changes = plan(spec, hermes, env, profile)
        for kind, where, key, have, want in changes:
            differing += 1
            label = "add   " if have is MISSING else "change"
            out(f"  {label}   {where}: {key}: {short(have)} -> {short(want)}")
        if not changes:
            out("  ok       every declared setting matches")
    if apply:
        done = apply_changes(hermes, cfg, env, out, restart=restart)
        if done:
            out(f"Applied {done} change(s).")
    return differing


def main(argv=None, env=None, hermes_factory=Hermes, out=print) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="make Hermes match, safely (default only reports)")
    ap.add_argument("--rollback", nargs="?", const="", metavar="NAME", help="put back a copy (newest by default)")
    ap.add_argument("--backups", action="store_true", help="list the copies")
    ap.add_argument("--no-restart", action="store_true", help="do not restart Hermes after a change")
    ap.add_argument("--file", help="registry file (default $NOVAK_HOME/registry/hermes.yaml)")
    args = ap.parse_args(argv)
    env = os.environ if env is None else env
    home = Path(env.get("NOVAK_HOME") or Path.home() / ".novak")
    path = Path(args.file) if args.file else home / "registry" / "hermes.yaml"
    env = layered(env, home)
    try:
        cfg = load_config(path)
        data_dir = cfg["data_dir"] or env.get("HERMES_DATA_DIR") or ""
        if not data_dir:
            raise ConfigError("Hermes' data folder is unknown: set HERMES_DATA_DIR in .env or data_dir: in the file")
        container = cfg["container"] or env.get("HERMES_CONTAINER_NAME") or "novak-hermes"
        hermes = hermes_factory(container, Path(data_dir))
        if args.backups:
            for n in list_backups(hermes):
                out(n)
            return 0
        if args.rollback is not None:
            rollback(hermes, cfg, args.rollback or None, out, restart=not args.no_restart)
            return 0
        differing = run(cfg, hermes, env, args.apply, out, restart=not args.no_restart)
    except (ConfigError, ApplyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not differing:
        out("Hermes matches the file.")
        return 0
    if not args.apply:
        out("Run again with --apply to make these changes.")
    return 0 if args.apply else 1


if __name__ == "__main__":
    sys.exit(main())
