#!/usr/bin/env python3
"""Keys for apps, each with a role: `novak key ...` and `novak role ...` (decision #89).

  keys.py list [PERSON]
  keys.py create PERSON --role ROLE --label TEXT [--expires 90d|YYYY-MM-DD]
  keys.py rotate ID
  keys.py revoke ID
  keys.py role [list]
  keys.py role show NAME

Keys are written to registry/keys.yaml as SHA-256 hashes, which the gateway rereads by itself. A key is
printed once, to stderr, when it is made or rotated. A revoked key stays listed, so the list is also the
record of what once had access.
"""
import argparse
import fnmatch
import json
import os
import secrets
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "gateway"))
import people  # noqa: E402
from novak_gateway import roles as roles_mod  # noqa: E402

HEADER = ("# Keys made for apps (`novak key`, decision #89). Only hashes are kept here: a key is shown once.\n"
          "# Edit with `novak key`; the gateway rereads this file by itself.\n")


def say(msg=""):
    print(msg, file=sys.stderr)


def keys_file() -> Path:
    return people.PEOPLE.with_name("keys.yaml")


def load_keys() -> dict:
    path = keys_file()
    if not path.exists():
        return {}
    try:
        keys = (yaml.safe_load(path.read_text()) or {}).get("keys") or {}
        if not isinstance(keys, dict) or not all(isinstance(v, dict) for v in keys.values()):
            raise ValueError
    except (yaml.YAMLError, AttributeError, ValueError):
        # Rewriting it would drop whatever could not be read, revocations among it.
        raise SystemExit(f"{path} cannot be read. Fix it, or restore it from a backup, before changing keys.")
    return keys


def save_keys(keys: dict):
    path = keys_file()
    if path.exists():
        people.backup(path)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(HEADER + yaml.safe_dump({"keys": keys}, sort_keys=False, width=100))
    tmp.chmod(0o644)               # hashes only; writable by its owner alone
    os.replace(tmp, path)


def all_roles() -> dict:
    gw = (people.load(people.GATEWAY).get("gateway")) or {}
    roles, problems = roles_mod.build(gw.get("roles"))
    for p in problems:
        say(f"warning: {p}")
    return roles


def person_or_die(name: str) -> dict:
    found = people.people_entries(people.load(people.PEOPLE)).get(name)
    if found is None:
        raise SystemExit(f"no such person: {name}")
    return found


def find_or_die(keys: dict, kid: str) -> dict:
    if kid not in keys:
        raise SystemExit(f"no such key: {kid} (see `novak key list`)")
    return keys[kid]


def expiry(value: str, today: date) -> str:
    if not value:
        return ""
    try:
        day = today + timedelta(days=int(value[:-1])) if value.endswith("d") else date.fromisoformat(value)
    except (ValueError, OverflowError):
        raise SystemExit("--expires takes a number of days like 90d, or a date like 2027-03-01")
    if day < today:
        raise SystemExit(f"{day} is already past")
    return day.isoformat()


def status(k: dict, today: str, people_now: dict, roles: dict) -> str:
    if k.get("revoked"):
        return f"revoked {k['revoked']}"
    if k.get("expires") and today > str(k["expires"]):
        return f"expired {k['expires']}"
    if k.get("person") not in people_now:
        return "REFUSED: no such person"
    if k.get("role") not in roles:
        return "REFUSED: no such role"
    return f"active until {k['expires']}" if k.get("expires") else "active"


def reach(person: dict, role) -> list[str]:
    """The person's entries this role lets a key reach."""
    return [e for e in person.get("entries") or [] if role.allows_entry(e)]


def show_once(key: str):
    port = os.environ.get("GATEWAY_PORT") or "13410"
    bind = os.environ.get("GATEWAY_BIND") or ""
    host = bind if bind not in ("", "0.0.0.0") else "<this host>"
    say(f"\nThe key (shown once, copy it now):\n  {key}\n")
    say(f"The app sends it as 'Authorization: Bearer <key>' to http://{host}:{port}/mcp")


def cmd_create(a):
    person = person_or_die(a.person)
    roles = all_roles()
    if a.role not in roles:
        raise SystemExit(f"no such role: {a.role} (one of: {', '.join(roles)})")
    label = a.label.strip()
    if not label or len(label) > 80 or not label.isprintable():
        raise SystemExit("--label says which app and device holds the key, in under 80 characters")
    keys = load_keys()
    today = date.today()
    expires = expiry(a.expires or "", today)
    kid = "k-" + secrets.token_hex(4)
    while kid in keys:
        kid = "k-" + secrets.token_hex(4)
    key, digest = people.new_key()
    record = {"person": a.person, "role": a.role, "label": label, "key_sha256": digest, "created": today.isoformat()}
    if expires:
        record["expires"] = expires
    keys[kid] = record
    save_keys(keys)
    role = roles[a.role]
    say(f"Made {kid} for {a.person}: {label}. Role {a.role}" + (f", until {expires}." if expires else ", no expiry."))
    say(f"  {role.description}")
    mine = reach(person, role)
    say(f"  Reaches entries: {', '.join(mine) or 'none'}; gateway tools: {', '.join(role.builtin) or 'none'}")
    if role.entries and not mine:
        say(f"  warning: {a.person} has no entry this role allows ({', '.join(role.entries)}), so it gets none.")
    show_once(key)
    return 0


def cmd_rotate(a):
    keys = load_keys()
    record = find_or_die(keys, a.id)
    if record.get("revoked"):
        raise SystemExit(f"{a.id} is revoked. Make a new key instead.")
    if record.get("expires") and date.today().isoformat() > str(record["expires"]):
        raise SystemExit(f"{a.id} expired on {record['expires']}. Make a new key instead.")
    key, record["key_sha256"] = people.new_key()
    record["rotated"] = date.today().isoformat()
    save_keys(keys)
    say(f"New secret for {a.id} ({record.get('label')}). The old one has stopped working.")
    show_once(key)
    return 0


def cmd_revoke(a):
    keys = load_keys()
    record = find_or_die(keys, a.id)
    if record.get("revoked"):
        say(f"{a.id} was already revoked on {record['revoked']}.")
        return 0
    record["revoked"] = date.today().isoformat()
    save_keys(keys)
    say(f"Revoked {a.id} ({record.get('label')}). It stops working from its next request.")
    return 0


def last_used(kid: str, used) -> str:
    if used is None:
        return "unknown (gateway not answering)"
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(used[kid])) if kid in used else "never"


def cmd_list(a):
    keys, roles = load_keys(), all_roles()
    people_now = people.people_entries(people.load(people.PEOPLE))
    try:
        used = json.loads(os.environ.get("NOVAK_KEY_USE") or "null")
    except ValueError:
        used = None
    today = date.today().isoformat()
    shown = {k: v for k, v in keys.items() if not a.person or v.get("person") == a.person}
    if not shown:
        say("No keys made with `novak key create` yet." if not keys else f"No keys for {a.person}.")
    for kid, k in shown.items():
        say(f"{kid}  {k.get('person')}  {k.get('role')}  {status(k, today, people_now, roles)}")
        say(f"    {k.get('label')}  (made {k.get('created')}, last used {last_used(kid, used)})")
    older = [n for n, p in people_now.items() if (p or {}).get("key_sha256") and (not a.person or n == a.person)]
    if older:
        say(f"\nAlso working, with no role (everything the person has): the older single key of "
            f"{', '.join(older)}. `novak person key NAME` replaces one.")
    return 0


def cmd_role(a):
    roles = all_roles()
    if a.action != "show":
        for name, r in roles.items():
            say(f"{name:14} {r.description}" + ("" if name in roles_mod.BUILT_IN else "  (from gateway.yaml)"))
        return 0
    if a.name not in roles:
        raise SystemExit(f"no such role: {a.name} (one of: {', '.join(roles)})")
    r = roles[a.name]
    say(f"{r.name}: {r.description}")
    say(f"  entries:       {', '.join(r.entries) or 'none'}")
    say(f"  within them:   {', '.join(r.tools) or 'any tool the person is offered'}")
    say(f"  gateway tools: {', '.join(r.builtin) or 'none'}")
    say(f"  may:           {', '.join(r.actions) or 'nothing'}" +
        ("  (a removal still asks the person's phone)" if "destructive" in r.actions else ""))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="novak key", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list"); p.add_argument("person", nargs="?"); p.set_defaults(fn=cmd_list)
    p = sub.add_parser("create"); p.add_argument("person"); p.add_argument("--role", required=True)
    p.add_argument("--label", required=True); p.add_argument("--expires"); p.set_defaults(fn=cmd_create)
    for name, fn in (("rotate", cmd_rotate), ("revoke", cmd_revoke)):
        p = sub.add_parser(name); p.add_argument("id"); p.set_defaults(fn=fn)
    p = sub.add_parser("role"); p.add_argument("action", nargs="?", default="list", choices=["list", "show"])
    p.add_argument("name", nargs="?"); p.set_defaults(fn=cmd_role)
    a = ap.parse_args(argv)
    if not people.PEOPLE.exists():
        raise SystemExit(f"No {people.PEOPLE}: run 'novak up' once to seed it.")
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
