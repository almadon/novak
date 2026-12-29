#!/usr/bin/env python3
"""Write the credentials the gateway needs, and only those, to gateway.env.

The gateway holds each person's backend credentials so no client has to. It
should hold exactly the ones its directory refers to, not every secret in
.env, so up.sh runs this after secrets are loaded into the environment and
compose passes the resulting file to that one container. The file is mode 600.
Names come from the registry's `auth:` fields for entries listed under people
or household, plus the gateway's own settings.
"""
import os
import re
import sys
from pathlib import Path

import yaml

NOVAK_HOME = Path(os.environ.get("NOVAK_HOME", Path.home() / ".novak"))
PLACEHOLDERS = {"", "set-in-keychain", "EDIT-ME", "changeme"}
OWN = ["GATEWAY_HA_TOKEN"]


def mail_token_name(instance, person: str) -> str:
    """Each person's own read-only MailFlow token: MAILFLOW_<instance>_<USER>_API_TOKEN."""
    return f"MAILFLOW_{instance}_{re.sub(r'[^A-Z0-9]', '_', str(person).upper())}_API_TOKEN"


def needed_names(registry_dir: Path) -> list[str]:
    def load(f):
        p = registry_dir / f
        return (yaml.safe_load(p.read_text()) or {}) if p.exists() else {}
    people = load("people.yaml")
    wanted = set((people.get("household") or {}).get("entries") or [])
    for person in (people.get("people") or {}).values():
        wanted |= set((person or {}).get("entries") or [])
    servers = [e for e in load("mcp-servers.yaml").get("servers") or [] if e.get("name") in wanted]
    # An address that is itself a credential (url_env) is passed like a token.
    names = {e["auth"] for e in servers if e.get("auth")} | {e["url_env"] for e in servers if e.get("url_env")}
    # The house tools run on one Home Assistant instance by id: HA_<id>_ADMIN_API_TOKEN. Its address is
    # GATEWAY_HA_URL, which compose already passes.
    ha = ((load("gateway.yaml").get("gateway") or {}).get("house") or {}).get("ha")
    if ha:
        names.add(f"HA_{ha}_ADMIN_API_TOKEN")
    mail = ((load("gateway.yaml").get("gateway") or {}).get("mail") or {})
    if mail.get("instance"):
        names |= {mail_token_name(mail["instance"], p) for p in mail.get("people") or []}
    if ((load("gateway.yaml").get("gateway") or {}).get("web") or {}).get("people"):
        names.add("BRAVE_API_KEY")                       # the gateway's own web search tool
    default = (load("gateway.yaml").get("gateway") or {}).get("notify_default") or {}
    notifies = [default, *((p or {}).get("notify") or {} for p in (people.get("people") or {}).values())]
    if any(n.get("kind") == "ntfy" for n in notifies):
        names.add("GATEWAY_NTFY_TOKEN")
    if (load("gateway.yaml").get("gateway") or {}).get("signin"):
        names.add("GATEWAY_APPROVALS_CLIENT_SECRET")       # the review page's Pocket ID sign-in
    return sorted(names | set(OWN))


def main() -> int:
    names = needed_names(NOVAK_HOME / "registry")
    lines, missing = [], []
    for n in names:
        v = os.environ.get(n, "")
        if v in PLACEHOLDERS:
            missing.append(n)
        else:
            lines.append(f"{n}={v}")
    target = NOVAK_HOME / "gateway.env"
    target.write_text("\n".join(lines) + ("\n" if lines else ""))
    target.chmod(0o600)
    if missing:
        print("gateway: no value yet for " + ", ".join(missing)
              + " (those entries will report 'credential not set')", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
