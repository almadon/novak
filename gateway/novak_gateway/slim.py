"""Shorter tool definitions for small models (decision #90).

Every tool a model is offered is sent again with every request, and a model with an 8,192-token window
(Spire's) has little to spare. Upstream servers write definitions for large models: long descriptions, a
dozen optional parameters, and JSON Schema that says things twice. This trims what costs tokens and
changes nothing a call needs: required parameters stay, and so does every name.

- Schema furniture goes: `$schema`, `title`, `additionalProperties`, `default: null`, the absurd integer
  bound 9007199254740991.
- `anyOf: [X, null]` becomes `X`.
- A description keeps its first paragraph, cut at `description_max` characters on a word boundary.
- `tool_params` in gateway.yaml can list the parameters a model is shown for a tool (`{entry-glob: {tool:
  [names]}}`). The rest are not offered; they were optional, so a call without them is still valid.
"""
from __future__ import annotations

import copy
import fnmatch

MAX_JS_INT = 9007199254740991
DROP = ("$schema", "title", "additionalProperties")


def _clean(node):
    if isinstance(node, list):
        return [_clean(n) for n in node]
    if not isinstance(node, dict):
        return node
    any_of = node.get("anyOf")
    if isinstance(any_of, list):
        rest = [n for n in any_of if not (isinstance(n, dict) and n.get("type") == "null")]
        if len(rest) == 1 and len(rest) < len(any_of):
            merged = {k: v for k, v in node.items() if k != "anyOf"}
            return _clean({**rest[0], **merged})
    out = {}
    for key, value in node.items():
        if key in DROP and not isinstance(value, dict):
            continue                      # a property can be *named* title: only its schema is a dict
        if key == "default" and value is None:
            continue
        if key == "maximum" and value == MAX_JS_INT:
            continue
        out[key] = _clean(value) if key != "properties" else {n: _clean(s) for n, s in value.items()}
    return out


def short_description(text: str, limit: int) -> str:
    text = (text or "").strip()
    first = text.split("\n\n", 1)[0].strip()
    if len(first) <= limit:
        return first
    cut = first[:limit].rsplit(" ", 1)[0].rstrip(",;:- ")
    return cut + "…"


def kept_params(rules: dict, entry_name: str, tool: str):
    for glob, tools in (rules or {}).items():
        if fnmatch.fnmatch(entry_name, glob) and tool in (tools or {}):
            return list(tools[tool])
    return None


def slim_tool(tool: dict, *, entry_name: str, rules: dict | None = None, description_max: int = 240) -> dict:
    out = dict(tool)
    out["description"] = short_description(tool.get("description") or "", description_max)
    schema = copy.deepcopy(tool.get("inputSchema"))
    if isinstance(schema, dict):
        keep = kept_params(rules or {}, entry_name, tool.get("name", ""))
        props = schema.get("properties")
        if keep is not None and isinstance(props, dict):
            required = set(schema.get("required") or [])
            schema["properties"] = {n: s for n, s in props.items() if n in keep or n in required}
        out["inputSchema"] = _clean(schema)
    return out
