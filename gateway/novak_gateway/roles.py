"""What a key issued for one app may reach (decision #89).

A role only takes away. What a key can use is what its person has, cut down to what the role allows, and a
connection's own headers can cut it down further but never widen it. The gateway checks the role when it
lists tools and again on every call.

No imports beyond the standard library: `novak key` on the host reads the same definitions.
"""
import fnmatch
import re
from dataclasses import dataclass

BUILTINS = ("house", "tasks", "profile", "mail", "web")       # the gateway's own tools
KINDS = ("read", "append", "modify", "destructive")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


@dataclass(frozen=True)
class Role:
    name: str
    description: str
    entries: tuple = ()      # globs over the person's entry names
    builtin: tuple = ()      # which of the gateway's own tools
    actions: tuple = ()      # kinds of action allowed; removals still need the person's yes
    tools: tuple = ()        # globs over <alias>__<tool> within the entries; empty = any of theirs
    after_search: str = "refuse"   # "approve": after a web search, reads go on and changes ask the phone (decision #103)

    def allows_action(self, kind: str) -> bool:
        return kind in self.actions

    def allows_builtin(self, name: str, kind: str) -> bool:
        return name in self.builtin and self.allows_action(kind)

    def allows_entry(self, entry_name: str) -> bool:
        return any(fnmatch.fnmatchcase(entry_name, g) for g in self.entries)

    def allows_tool(self, namespaced: str) -> bool:
        return not self.tools or any(fnmatch.fnmatchcase(namespaced, g) for g in self.tools)


BUILT_IN = {r.name: r for r in (
    Role("personal", "Everything the person has. Removals still ask their phone.",
         ("*",), BUILTINS, KINDS),
    Role("read-only", "Looks things up in the person's tools. No changes, no web search.",
         ("*",), ("house", "tasks", "profile", "mail"), ("read",)),
    Role("gtd", "Mail (read, and draft if enabled) and Tududi. Removals still ask their phone.",
         ("tududi-*",), ("mail", "tasks", "profile"), KINDS),
    Role("code-memory", "Saves and recalls notes about code projects, and nothing else.",
         ("code-memory-*",), (), ("read", "append"), ("code_memory_*__recall", "code_memory_*__retain")),
    Role("house-control", "The state of the house and its device controls. No memory, notes or tasks.",
         (), ("house",), ("read", "modify")),
)}


def _strings(raw: dict, field: str, allowed=None) -> tuple:
    value = raw.get(field) or []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError(f"'{field}' must be a list")
    if allowed:
        unknown = [v for v in value if v not in allowed]
        if unknown:
            raise ValueError(f"'{field}' has unknown {', '.join(unknown)} (use {', '.join(allowed)})")
    return tuple(value)


def build(custom) -> tuple[dict, list[str]]:
    """(roles by name, problems). A custom role that is wrong is left out, so its keys are refused; a
    built-in name cannot be redefined, so a role always means what its name says."""
    out, problems = dict(BUILT_IN), []
    if custom and not isinstance(custom, dict):
        return out, ["roles: must be a mapping of name to definition"]
    for name, raw in (custom or {}).items():
        try:
            if name in BUILT_IN:
                raise ValueError("is built in and cannot be redefined")
            if not NAME_RE.match(str(name)):
                raise ValueError("use a-z, 0-9 and hyphens")
            if not isinstance(raw, dict):
                raise ValueError("must be a mapping")
            extra = set(raw) - {"description", "entries", "builtin", "actions", "tools", "after_search"}
            if extra:
                raise ValueError(f"unknown setting {', '.join(sorted(extra))}")
            after = str(raw.get("after_search") or "refuse")
            if after not in ("refuse", "approve"):
                raise ValueError("after_search must be refuse or approve")
            out[name] = Role(name, str(raw.get("description") or ""), _strings(raw, "entries"),
                             _strings(raw, "builtin", BUILTINS), _strings(raw, "actions", KINDS), _strings(raw, "tools"), after)
        except ValueError as exc:
            problems.append(f"role '{name}': {exc}")
    return out, problems
