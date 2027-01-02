"""Who exists and what each person may reach.

Two files, both under the deployment's registry/ folder:
  people.yaml   the directory: people, their sign-in names, their entries
  gateway.yaml  behaviour: clients that may vouch for a user, policy, timeouts
The MCP registry (mcp-servers.yaml) says where each entry lives and which
variable holds its credential. Nothing here holds a secret, only hashes of
the keys people and clients present and the NAMES of credential variables.
"""
import hashlib
import hmac
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import roles as roles_mod

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class ConfigError(ValueError):
    pass


def sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def key_matches(presented: str, stored_hash: str | None) -> bool:
    return bool(presented and stored_hash) and hmac.compare_digest(sha256(presented), stored_hash)


@dataclass
class Entry:
    name: str
    url: str
    token_env: str | None
    kind: str                      # external | container
    url_env: str | None = None     # the address is a secret, held in this variable
    user: str | None = None        # whose account the credential is, when the entry says
    instance_name: str | None = None   # a friendly name for the server the entry is an account on
    org: str | None = None             # the organisation that server belongs to
    service: str | None = None         # which kind of server (tududi, outline), when the entry says
    instance: str | None = None        # which server of that kind (1, 2 or a short name)

    @property
    def alias(self) -> str:        # tool-name prefix: hindsight-alice -> hindsight_alice
        return self.name.replace("-", "_")


@dataclass
class Person:
    name: str
    names: list[str]
    emails: list[str]
    entries: list[str]
    key_sha256: str | None = None
    notify: dict = field(default_factory=dict)


@dataclass
class IssuedKey:
    """A key made for one app: whose it is and what its role lets it do (decision #89)."""
    id: str
    person: str
    role: str
    key_sha256: str
    label: str = ""
    expires: str = ""          # YYYY-MM-DD, valid through that day; empty = no expiry
    revoked: str = ""

    def live(self, today: str) -> bool:
        return not self.revoked and (not self.expires or today <= self.expires)


@dataclass
class Directory:
    people: dict[str, Person]
    household_entries: list[str]
    household_key_sha256: str | None
    entries: dict[str, Entry]
    settings: dict
    loaded_mtimes: tuple = ()
    keys: list = field(default_factory=list)
    roles: dict = field(default_factory=lambda: dict(roles_mod.BUILT_IN))
    problems: list = field(default_factory=list)      # what was left out while loading
    disabled: list = field(default_factory=list)      # registry entries switched off: name, kind, service, instance, instance_name, org, user

    def find_person(self, who: str) -> Person | None:
        who = who.strip().lower()
        for p in self.people.values():
            if who == p.name or who in (n.lower() for n in p.names) or who in (e.lower() for e in p.emails):
                return p
        return None

    def issued_by_key(self, key: str) -> IssuedKey | None:
        return next((k for k in self.keys if key_matches(key, k.key_sha256)), None)

    def person_by_key(self, key: str) -> Person | None:
        return next((p for p in self.people.values() if key_matches(key, p.key_sha256)), None)

    def entries_for(self, person: Person | None) -> list[Entry]:
        names = person.entries if person else self.household_entries
        return [self.entries[n] for n in names if n in self.entries]


def tool_allowed(filters: list, entry_name: str, tool: str) -> bool:
    """Whether a model may be offered (and may call) this tool.

    `tool_filters` is a list of {entries: <glob>, allow: [globs], deny: [globs]},
    applied in order; the first filter whose `entries` glob matches the entry
    decides. With `allow`, only matching tools pass; `deny` then removes tools. A
    large tool list costs a small model its context and its judgement, so each
    kind of entry should offer the handful of tools people actually use.
    """
    import fnmatch
    for f in filters or []:
        if fnmatch.fnmatch(entry_name, f.get("entries", "*")):
            allow, deny = f.get("allow"), f.get("deny") or []
            if allow is not None and not any(fnmatch.fnmatch(tool, g) for g in allow):
                return False
            return not any(fnmatch.fnmatch(tool, g) for g in deny)
    return True


def _load_yaml(path: Path) -> dict:
    return (yaml.safe_load(path.read_text()) or {}) if path.exists() else {}


def build_entries(registry: dict) -> dict[str, Entry]:
    out = {}
    for e in registry.get("servers") or []:
        if not e.get("enabled", False) or not e.get("name"):
            continue
        if e.get("kind") == "external":
            url, url_env = e.get("url") or "", e.get("url_env")
            if not (url or url_env) or "EDIT-ME" in url:
                continue
            out[e["name"]] = Entry(e["name"], url, e.get("auth"), "external", url_env, e.get("user"), e.get("instance_name"), e.get("org"), e.get("service"), str(e["instance"]) if e.get("instance") is not None else None)
        else:  # a container the reconciler runs, reachable by service name
            out[e["name"]] = Entry(e["name"], f"http://{e['name']}-mcp:8000/mcp", None, "container", None, e.get("user"), e.get("instance_name"), e.get("org"), e.get("service"), str(e["instance"]) if e.get("instance") is not None else None)
    return out


def disabled_entries(registry: dict) -> list[dict]:
    """Entries the registry keeps but has switched off, so the console can offer to switch them on. Names only."""
    out = []
    for e in registry.get("servers") or []:
        if e.get("enabled", False) or not e.get("name"):
            continue
        out.append({"name": str(e["name"]), "kind": "container" if e.get("kind") != "external" else "external",
                    "service": str(e.get("service") or ""), "instance": str(e["instance"]) if e.get("instance") is not None else "",
                    "instance_name": str(e.get("instance_name") or ""), "org": str(e.get("org") or ""), "user": str(e.get("user") or "")})
    return out


DEFAULT_SETTINGS = {
    "username_claim": "preferred_username",
    "confirm": ["destructive"],
    "confirm_timeout_s": 180,
    "tool_overrides": {},
    "arg_rules": {},
    "house": {},
    "mail": {},
    "web": {},
    "notify_groups": {},
    "approval_helper": "",
    "pending_helper": "",
    "approval_page": "",
    "tool_filters": [],
    "tool_params": {},
    "slim_tools": True,
    "description_max": 240,
    "clients": [],
    "admin": {},
    "oidc": {},
    "notify_default": {},
    "queue": {},
    "signin": {},
}


DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def load_keys(path: Path) -> tuple[list, list[str]]:
    """(keys, problems). Whatever cannot be read is left out, so it opens nothing. A file that cannot be
    read at all must not leave the last good list in force: a key revoked in it would go on working."""
    try:
        raw = _load_yaml(path).get("keys") or {}
        items = list(raw.items())
    except (yaml.YAMLError, AttributeError, OSError, UnicodeError):
        return [], [f"{path.name} cannot be read: every issued key is refused until it is fixed"]
    keys, problems = [], []
    for kid, k in items:
        k = k if isinstance(k, dict) else {}
        expires, revoked = str(k.get("expires") or ""), str(k.get("revoked") or "")
        if not all(isinstance(k.get(f), str) and k[f] for f in ("person", "role", "key_sha256")) \
                or (expires and not DATE_RE.match(expires)):
            problems.append(f"key '{kid}': incomplete or has a bad expiry date, so it is refused")
            continue
        keys.append(IssuedKey(str(kid), k["person"], k["role"], k["key_sha256"], str(k.get("label") or ""),
                              expires, revoked))
    return keys, problems


def load(registry_dir: Path) -> Directory:
    p = registry_dir
    people_raw = _load_yaml(p / "people.yaml")
    gw_raw = (_load_yaml(p / "gateway.yaml").get("gateway")) or {}
    reg_raw = _load_yaml(p / "mcp-servers.yaml")
    entries = build_entries(reg_raw)
    settings = {**DEFAULT_SETTINGS, **gw_raw}

    people = {}
    for name, raw in (people_raw.get("people") or {}).items():
        if not NAME_RE.match(name):
            raise ConfigError(f"person name {name!r}: use a-z, 0-9 and hyphens")
        raw = raw or {}
        people[name] = Person(
            name=name, names=[str(n) for n in raw.get("names") or [name]],
            emails=[str(e) for e in raw.get("emails") or []],
            entries=list(raw.get("entries") or []), key_sha256=raw.get("key_sha256"),
            notify=raw.get("notify") or {})
    seen = {}
    for person in people.values():
        for ident in [person.name, *person.names, *person.emails]:
            if seen.setdefault(ident.lower(), person.name) != person.name:
                raise ConfigError(f"'{ident}' belongs to both {seen[ident.lower()]} and {person.name}")
    hh = people_raw.get("household") or {}
    roles, role_problems = roles_mod.build(gw_raw.get("roles"))
    keys, key_problems = load_keys(p / "keys.yaml")
    # Two people must never share an entry that is personal to one of them.
    return Directory(people=people, household_entries=list(hh.get("entries") or []),
                     household_key_sha256=hh.get("key_sha256"), entries=entries,
                     settings=settings, loaded_mtimes=mtimes(p), keys=keys, roles=roles,
                     problems=role_problems + key_problems, disabled=disabled_entries(reg_raw))


def mtimes(registry_dir: Path) -> tuple:
    return tuple((registry_dir / f).stat().st_mtime if (registry_dir / f).exists() else 0
                 for f in ("people.yaml", "gateway.yaml", "mcp-servers.yaml", "keys.yaml"))


def validate(d: Directory) -> list[str]:
    """Problems worth reporting at startup and by `check`; not fatal."""
    problems = list(d.problems)
    queue = d.settings.get("queue") or {}
    if queue:
        if not isinstance(queue.get("hours"), (int, float)) or not 0 < queue["hours"] <= 168:
            problems.append("queue.hours must be a number of hours from 1 to 168, so nothing is queued")
        for i, check in enumerate(queue.get("checks") or []):
            if not (isinstance(check, dict) and check.get("entries") and check.get("tools")
                    and (check.get("read") or {}).get("tool")):
                problems.append(f"queue.checks[{i}] needs entries, tools and read.tool, so it is ignored")
    for k in d.keys:
        if not k.revoked and (k.person not in d.people or k.role not in d.roles):
            problems.append(f"key '{k.id}': unknown {'person' if k.person not in d.people else 'role'}, so it is refused")
    for person in d.people.values():
        for n in person.entries:
            if n not in d.entries:
                problems.append(f"{person.name}: entry '{n}' is not an enabled entry in mcp-servers.yaml")
    for n in d.household_entries:
        if n not in d.entries:
            problems.append(f"household: entry '{n}' is not an enabled entry in mcp-servers.yaml")
    # An entry that says whose account it is must be listed for that person only: this
    # is what stops one person's token being attached to another by a slip of the pen.
    for person in d.people.values():
        for n in person.entries:
            entry = d.entries.get(n)
            if entry and entry.user and entry.user != person.name:
                problems.append(f"{person.name}: entry '{n}' is {entry.user}'s account, not {person.name}'s")
    for n in d.household_entries:
        entry = d.entries.get(n)
        if entry and entry.user:
            problems.append(f"household: entry '{n}' is {entry.user}'s own account and cannot be shared with the household")
    owners: dict[str, list[str]] = {}
    for person in d.people.values():
        for n in person.entries:
            owners.setdefault(n, []).append(person.name)
    for n, who in owners.items():
        if len(who) > 1:
            problems.append(f"entry '{n}' is listed for {', '.join(who)}: one credential, several people. "
                            "Give each person their own entry, or list it under household.")
        if n in d.household_entries:
            problems.append(f"entry '{n}' is both personal ({who[0]}) and household")
    return problems
