#!/usr/bin/env python3
"""Reads, checks and rewrites a deployment's .env. Prints setting names, never values.

  envfile.py missing ENV EXAMPLE    settings the example has and .env does not
  envfile.py adopt   ENV EXAMPLE    append those, with their comments
  envfile.py check   ENV EXAMPLE    report lines that would be misread
  envfile.py tidy    ENV EXAMPLE    rewrite .env in the example's order, comments once

With --secrets-file (Linux), secrets live outside .env, so adopt and tidy never write them into it.
--secret NAME (repeatable) names a secret; *_KEY, *_TOKEN, *_SECRET and *_PASSWORD count too.
"""
from __future__ import annotations

import argparse
import os
import re
import sys

SETTING = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
# A setting the example offers but leaves off: "# NAME=" or "# NAME=value". It is still a known name.
OFFERED = re.compile(r"^# ?([A-Z][A-Z0-9_]*)=(.*)$")
SECRET_NAME = re.compile(r"(_KEY|_TOKEN|_SECRET|_PASSWORD)$")
PLACEHOLDERS = {"", "set-in-keychain", "EDIT-ME", "changeme"}
ADOPTED = re.compile(r"^# .*Added by 'novak drift --adopt'")
NOTE = re.compile(r"^# [A-Z0-9_]+ is a secret: novak secret set [A-Z0-9_]+$")
HEADER = "# ── Added by 'novak drift --adopt' ──────────────────────────"
OWN = "# ── Settings not in .env.example ─────────────────────────────"


def read(path: str) -> list:
    with open(path, encoding="utf-8") as f:
        return f.read().split("\n")


def settings(lines: list) -> dict:
    """Name to value. A repeated name takes its last value, as docker compose does."""
    return {m.group(1): m.group(2) for m in map(SETTING.match, lines) if m}


def is_secret(name: str, secrets: set) -> bool:
    return name in secrets or bool(SECRET_NAME.search(name))


def kept_elsewhere(name: str, example_value: str, secrets: set, split: bool) -> bool:
    return split and is_secret(name, secrets) and example_value in PLACEHOLDERS


def missing(env: list, example: list, secrets: set, split: bool) -> list:
    have = settings(env)
    return [n for n, v in settings(example).items() if n not in have and not kept_elsewhere(n, v, secrets, split)]


def adopt(env: list, example: list, secrets: set, split: bool) -> tuple:
    wanted = set(missing(env, example, secrets, split))
    block, out, added = [], [], []
    for line in example:
        m = SETTING.match(line)
        if not m:
            block = block + [line] if line.strip() else []
            continue
        if m.group(1) in wanted:
            out += block + [line]
            added.append(m.group(1))
        block = []
    if not out:
        return env, added
    head = [] if any(ADOPTED.match(x) for x in env) else [HEADER]
    body = env[:-1] if env and env[-1] == "" else env
    return body + [""] + head + out + [""], added


def check(env: list, secrets: set, split: bool) -> list:
    problems, seen = [], {}
    for number, line in enumerate(env, 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = SETTING.match(line)
        if not m:
            problems.append(f"line {number} is not NAME=value")
            continue
        name, value = m.group(1), m.group(2)
        if any(ord(c) < 32 and c != "\t" for c in value):
            problems.append(f"line {number} ({name}) has control characters in its value")
        if name in seen:
            problems.append(f"{name} is set twice (lines {seen[name]} and {number}); the last one wins")
        seen[name] = number
        if split and is_secret(name, secrets) and value not in PLACEHOLDERS:
            problems.append(f"{name} looks like a secret: run novak secret migrate")
    return problems


def tidy(env: list, example: list, secrets: set, split: bool) -> list:
    bad = [n for n, x in enumerate(env, 1) if x.strip() and not x.lstrip().startswith("#") and not SETTING.match(x)]
    if bad:
        raise ValueError(f"fix these lines first, they are not NAME=value: {', '.join(map(str, bad))}")
    values = settings(env)
    shipped = {x.strip() for x in example}
    # Comments the person wrote themselves travel with the setting that follows them.
    notes, pending = {}, []
    for line in env:
        m = SETTING.match(line)
        if m:
            if pending:
                notes.setdefault(m.group(1), []).extend(pending)
            pending = []
        elif line.lstrip().startswith("#") and line.strip() not in shipped and not ADOPTED.match(line) and not NOTE.match(line) and line != OWN:
            pending.append(line)
    out, used = [], set()
    real = set(settings(example))
    for line in example:
        m = SETTING.match(line)
        if not m:
            # A setting the example only offers (commented out) that this deployment has set:
            # write it here, in its section, instead of leaving it in the block at the end.
            o = OFFERED.match(line)
            if o and o.group(1) in values and o.group(1) not in real and o.group(1) not in used:
                out += notes.get(o.group(1), [])
                out.append(f"{o.group(1)}={values[o.group(1)]}")
                used.add(o.group(1))
            else:
                out.append(line)
            continue
        name = m.group(1)
        used.add(name)
        out += notes.get(name, [])
        if split and is_secret(name, secrets) and values.get(name, m.group(2)) in PLACEHOLDERS:
            out.append(f"# {name} is a secret: novak secret set {name}")
        else:
            out.append(f"{name}={values.get(name, m.group(2))}")
    extra = [n for n in values if n not in used]
    if extra or pending:
        while out and not out[-1]:
            out.pop()
        out += ["", OWN]
        for name in extra:
            out += notes.get(name, []) + [f"{name}={values[name]}"]
        out += pending
    while out and not out[-1]:
        out.pop()
    return out + [""]


def write(path: str, lines: list) -> None:
    # In place, so the file keeps its owner and mode.
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("missing", "adopt", "check", "tidy"))
    ap.add_argument("env")
    ap.add_argument("example")
    ap.add_argument("--secrets-file", action="store_true")
    ap.add_argument("--secret", action="append", default=[])
    a = ap.parse_args(argv)
    env, example, secrets = read(a.env), read(a.example), set(a.secret)
    if a.command == "missing":
        print("\n".join(missing(env, example, secrets, a.secrets_file)))
    elif a.command == "adopt":
        lines, added = adopt(env, example, secrets, a.secrets_file)
        if added:
            write(a.env, lines)
        print(" ".join(added))
    elif a.command == "check":
        problems = check(env, secrets, a.secrets_file)
        print("\n".join(problems))
        return 1 if problems else 0
    else:
        try:
            lines = tidy(env, example, secrets, a.secrets_file)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 1
        backup = a.env + ".before-tidy"
        with open(os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            f.write("\n".join(env))
        write(a.env, lines)
        print(f"{len(env)} lines to {len(lines)}; the old file is {backup}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
