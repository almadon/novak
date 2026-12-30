#!/usr/bin/env python3
"""
What each client has installed and switched on, so the console can show it (decision #104).

Hermes and Open WebUI keep their own tools, plugins and functions, and the gateway cannot see them. This
reads them from the clients' own interfaces and writes one JSON file the gateway serves to the console. It
only reads. `registry/clients.yaml` can say what is expected; anything enabled that it does not list is
flagged, not changed. Without that file nothing is flagged.

Hermes: `hermes tools list` per platform, `hermes plugins list --json` and `hermes mcp list`, through
`docker exec`. Open WebUI: its admin API, with the key `novak owui` uses (OWUI_ADMIN_API_KEY).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import yaml

ROW_RE = re.compile(r"^\s*([✓✗])\s+(enabled|disabled)\s+([A-Za-z0-9_.-]+)\s+(.*)$")
MCP_RE = re.compile(r"^\s+([A-Za-z0-9_.-]+)\s+(\S+)\s+(all|\d+|\S+)\s+[✓✗]\s+(enabled|disabled)\s*$")


class ReportError(Exception):
    pass


# --- Hermes -----------------------------------------------------------------------------
def parse_tools(text: str) -> list:
    """`hermes tools list` -> [{name, label, enabled, group}] for toolsets (not MCP servers)."""
    rows, group = [], ""
    for line in text.splitlines():
        if line.rstrip().endswith(":") and not line.startswith(" "):
            group = "mcp" if line.startswith("MCP") else ("plugin" if line.startswith("Plugin") else "built-in")
            continue
        m = ROW_RE.match(line)
        if m and group != "mcp":
            rows.append({"name": m.group(3), "label": m.group(4).strip(), "enabled": m.group(2) == "enabled",
                         "group": group or "built-in"})
    return rows


def parse_mcp(text: str) -> list:
    """`hermes mcp list` -> [{name, url, tools, enabled}]."""
    out = []
    for line in text.splitlines():
        m = MCP_RE.match(line)
        if m and m.group(1) != "Name":
            out.append({"name": m.group(1), "url": m.group(2), "tools": m.group(3), "enabled": m.group(4) == "enabled"})
    return out


class Hermes:
    def __init__(self, container: str, run=subprocess.run):
        self.container, self._run = container, run

    def _exec(self, *args, timeout=120) -> str:
        r = self._run(["docker", "exec", "-e", "HERMES_HOME=/opt/data", self.container, "hermes", *args],
                      capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0:
            raise ReportError(f"hermes {' '.join(args)} failed: {((r.stdout or '') + (r.stderr or '')).strip()[-200:]}")
        return r.stdout or ""

    def report(self, platforms) -> dict:
        out = {"platforms": {}}
        for p in platforms:
            out["platforms"][p] = parse_tools(self._exec("tools", "list", "--platform", p))
        out["mcp"] = parse_mcp(self._exec("mcp", "list"))
        plugins = json.loads(self._exec("plugins", "list", "--json") or "[]")
        bundled = [x for x in plugins if x.get("source") == "bundled"]
        out["plugins"] = [{"name": x["name"], "enabled": x.get("status") == "enabled", "version": x.get("version", ""),
                           "source": x.get("source", "")} for x in plugins if x.get("source") != "bundled"]
        out["bundled_plugins"] = {"enabled": sum(1 for x in bundled if x.get("status") == "enabled"), "total": len(bundled)}
        return out


# --- Open WebUI --------------------------------------------------------------------------
class OpenWebUI:
    def __init__(self, base: str, key: str, timeout: float = 30):
        self.base, self.key, self.timeout = base.rstrip("/"), key, timeout

    def get(self, path: str):
        req = urllib.request.Request(self.base + path, headers={"Authorization": f"Bearer {self.key}"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read() or "null")
        except urllib.error.HTTPError as exc:
            raise ReportError(f"Open WebUI {path}: {exc.code}") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise ReportError(f"cannot reach Open WebUI at {self.base}: {exc}") from exc

    def report(self) -> dict:
        tools = self.get("/api/v1/tools/") or []
        funcs = self.get("/api/v1/functions/") or []
        servers = (self.get("/api/v1/configs/tool_servers") or {}).get("TOOL_SERVER_CONNECTIONS") or []
        return {
            # a tool server also appears here as a tool (id "server:mcp:..."): it is listed under tool_servers
            "tools": [{"id": t.get("id"), "name": t.get("name"), "enabled": True} for t in tools
                      if not str(t.get("id", "")).startswith("server:")],
            "functions": [{"id": f.get("id"), "name": f.get("name"), "type": f.get("type"),
                           "enabled": bool(f.get("is_active")), "global": bool(f.get("is_global"))} for f in funcs],
            "tool_servers": [{"id": (s.get("info") or {}).get("id") or s.get("id") or s.get("url"),
                              "name": (s.get("info") or {}).get("name") or "", "enabled": (s.get("config") or {}).get("enable", True)}
                             for s in servers],
        }


# --- what is expected ---------------------------------------------------------------------
def load_expected(path: Path) -> dict:
    if not path.exists():
        return {}
    cfg = (yaml.safe_load(path.read_text()) or {}).get("clients") or {}
    if not isinstance(cfg, dict):
        raise ReportError(f"{path}: 'clients' must be a mapping")
    return cfg


def _flag(items, expected, key="name"):
    allowed = set(expected)
    for it in items:
        it["flag"] = "not listed" if it.get("enabled") and it[key] not in allowed else ""


def apply_expectations(report: dict, expected: dict) -> dict:
    """Mark what is enabled but not listed. A client with no `expected` block is only reported."""
    h, hx = report.get("hermes"), (expected.get("hermes") or {}).get("expected")
    if h is not None:
        h["checked"] = hx is not None
        if hx is not None:
            for items in h["platforms"].values():
                _flag(items, hx.get("toolsets") or [])
            _flag(h["mcp"], hx.get("mcp") or [])
            _flag(h["plugins"], hx.get("plugins") or [])
    o, ox = report.get("openwebui"), (expected.get("openwebui") or {}).get("expected")
    if o is not None:
        o["checked"] = ox is not None
        if ox is not None:
            _flag(o["tools"], ox.get("tools") or [], "id")
            _flag(o["functions"], ox.get("functions") or [], "id")
            _flag(o["tool_servers"], ox.get("tool_servers") or [], "id")
    flagged = 0
    for section in report.values():
        for v in section.values() if isinstance(section, dict) else ():
            groups = v.values() if isinstance(v, dict) else [v]
            for g in groups:
                if isinstance(g, list):
                    flagged += sum(1 for it in g if isinstance(it, dict) and it.get("flag"))
    report["flagged"] = flagged
    return report


def collect(expected: dict, hermes: Hermes | None, owui: OpenWebUI | None, now=time.time) -> dict:
    report, problems = {}, []
    platforms = (expected.get("hermes") or {}).get("platforms") or ["cli", "api_server"]
    for name, client, call in (("hermes", hermes, lambda c: c.report(platforms)), ("openwebui", owui, lambda c: c.report())):
        if client is None:
            continue
        try:
            report[name] = call(client)
        except (ReportError, OSError, subprocess.SubprocessError, ValueError) as exc:
            problems.append(f"{name}: {exc}")
    report = apply_expectations(report, expected)
    report["problems"], report["at"] = problems, int(now())
    return report


def main(argv=None, env=None, run=subprocess.run) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", help="write the JSON here (default: $NOVAK_HOME/status/clients.json)")
    ap.add_argument("--stdout", action="store_true", help="print the JSON instead of writing it")
    args = ap.parse_args(argv)
    env = os.environ if env is None else env
    home = Path(env.get("NOVAK_HOME") or Path.home() / ".novak")
    try:
        expected = load_expected(home / "registry" / "clients.yaml")
    except (ReportError, yaml.YAMLError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    hermes = Hermes(env.get("HERMES_CONTAINER_NAME") or "novak-hermes", run) if env.get("HERMES_ENABLED", "true") != "false" else None
    key = env.get("OWUI_ADMIN_API_KEY", "")
    bind = env.get("OPENWEBUI_BIND") or ""
    url = f"http://{'127.0.0.1' if bind in ('', '0.0.0.0') else bind}:{env.get('OPENWEBUI_PORT') or '13400'}"
    owui = OpenWebUI(url, key) if key and not key.startswith("EDIT") else None
    report = collect(expected, hermes, owui)
    text = json.dumps(report, indent=1, sort_keys=True)
    if args.stdout:
        print(text)
        return 0
    path = Path(args.out) if args.out else home / "status" / "clients.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text)
    tmp.replace(path)
    path.chmod(0o644)
    print(f"{path}: {report['flagged']} flagged" + (f", problems: {'; '.join(report['problems'])}" if report["problems"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
