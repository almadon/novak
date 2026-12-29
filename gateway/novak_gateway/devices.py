"""Thermostats, fans, media players and scenes for the house tools (decision #87).

Lights are harmless. These are less so, and the limits live here, not in a prompt:
- Thermostats: only those listed in `gateway.yaml` are seen or changed. A target outside the temperature
  limits is refused, never rounded into range. Turning one off needs the person's yes on their phone. A
  change counts as done only when Home Assistant reads it back.
- Media: volume has a ceiling, and only pause and stop may be aimed at every player at once.
- Scenes: one that touches anything but lights, fans and media players, or does not list what it
  touches, needs the person's yes: a scene can unlock a door.
"""
import fnmatch
import json
import re
import time

MAX_SHOWN = 30
READ_BACK_TRIES, READ_BACK_GAP_S = 5, 1.5
SAFE_SCENE_DOMAINS = {"light", "fan", "media_player"}
DEFAULT_LIMITS = {"F": (60, 80), "C": (16, 27)}
DEFAULT_MAX_VOLUME = 80

ATTRS = {
    "climate": ("temperature", "target_temp_low", "target_temp_high", "current_temperature", "hvac_modes",
                "min_temp", "max_temp"),
    "fan": ("percentage",),
    "media_player": ("volume_level", "supported_features", "media_title"),
    "scene": ("entity_id",),
}

# media action -> (service, feature bit it needs, states it applies to: None means any available player)
MEDIA = {
    "play": ("media_play", 16384, ("paused", "idle")),
    "pause": ("media_pause", 1, ("playing",)),
    "stop": ("media_stop", 4096, ("playing", "paused")),
    "next": ("media_next_track", 32, ("playing", "paused")),
    "previous": ("media_previous_track", 16, ("playing", "paused")),
    "volume": ("volume_set", 4, None),
    "volume_up": ("volume_up", 1024 | 4, None),
    "volume_down": ("volume_down", 1024 | 4, None),
    "mute": ("volume_mute", 8, None),
    "unmute": ("volume_mute", 8, None),
    "on": ("turn_on", 128, None),
    "off": ("turn_off", 256, None),
}
EVERYWHERE = ("all", "everywhere", "house", "whole house", "everything")


def _where(description):
    return {"type": "string", "description": description}


TOOLS = [
    {"name": "climate_set",
     "description": "Change thermostats by name, floor or area. For one holding a low-high range, give low "
                    "and/or high, or change_by. Turning off asks the person's phone.",
     "inputSchema": {"type": "object", "required": ["where"], "properties": {
         "where": _where("Names, floors or areas, comma separated, or 'all'."),
         "temperature": {"type": "number"}, "low": {"type": "number"}, "high": {"type": "number"},
         "change_by": {"type": "number", "description": "Degrees warmer (+) or cooler (-)."},
         "mode": {"type": "string", "enum": ["off", "heat", "cool", "heat_cool"]}}}},
    {"name": "fan_set",
     "description": "Turn fans on or off, or set their speed.",
     "inputSchema": {"type": "object", "required": ["where"], "properties": {
         "where": _where("Fan names, floors or areas, or 'all'."),
         "state": {"type": "string", "enum": ["on", "off"]},
         "percentage": {"type": "integer", "description": "Speed, 1 to 100."}}}},
    {"name": "media_set",
     "description": "Control speakers and TVs that are on.",
     "inputSchema": {"type": "object", "required": ["where", "action"], "properties": {
         "where": _where("Player names or areas; 'all' only to pause or stop."),
         "action": {"type": "string", "enum": list(MEDIA)},
         "volume_pct": {"type": "integer", "description": "For volume: 0 to 100."}}}},
    {"name": "scene_run",
     "description": "Run a scene by name.",
     "inputSchema": {"type": "object", "required": ["name"], "properties": {"name": {"type": "string"}}}},
]


def _text(msg: str, error=False) -> dict:
    return {"content": [{"type": "text", "text": msg}], "isError": error}


def _norm(s) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\[\]]", " ", str(s or "")).strip().lower())


def _num(v):
    return None if v is None else (int(v) if float(v) == int(float(v)) else round(float(v), 1))


def snapshot_template(domain: str) -> str:
    attrs = ", ".join(f"s.attributes.get('{a}')" for a in ATTRS[domain])
    return ("{% set ns = namespace(rows=[]) %}{% for s in states." + domain + " %}"
            "{% set a = area_id(s.entity_id) %}{% set ns.rows = ns.rows + [[s.entity_id, s.name, s.state, "
            "area_name(s.entity_id), floor_name(a) if a else none, " + attrs + "]] %}{% endfor %}"
            "{{ ns.rows | tojson }}")


class Device:
    def __init__(self, domain, row):
        self.id, self.name, self.state, self.area, self.floor = row[:5]
        self.attr = dict(zip(ATTRS[domain], row[5:]))

    @property
    def available(self):
        return self.state not in ("unavailable", "unknown")


def match(devices, where: str):
    """Devices for names, floors or areas, comma separated, or 'all'. (picked, words that matched nothing)."""
    words = [_norm(w) for w in re.split(r"[;,]| and ", where or "") if _norm(w)]
    if any(w in EVERYWHERE for w in words):
        return list(devices), []
    picked, unmatched = [], []
    for w in words:
        floor = re.fullmatch(r"(?:floor|level|l)\s*(\d+)(?:st|nd|rd|th)?", w) or re.fullmatch(r"(\d+)(?:st|nd|rd|th)? floor", w)
        exact = [d for d in devices if w == _norm(d.name)]
        if exact:
            hit = exact
        elif floor:
            tag = re.compile(rf"\bl{floor.group(1)}\b")
            hit = [d for d in devices if any(tag.search(_norm(x)) for x in (d.name, d.area, d.floor))]
        else:
            hit = [d for d in devices if any(w in _norm(x) for x in (d.name, d.area, d.floor))]
        if hit:
            picked += [d for d in hit if d not in picked]
        else:
            unmatched.append(w)
    return picked, unmatched


class Devices:
    def __init__(self, config, sleep=time.sleep):
        self.config, self.sleep = config or {}, sleep

    def read(self, ha, domain: str) -> list[Device]:
        try:
            rows = json.loads(ha.template(snapshot_template(domain)))
        except (ValueError, TypeError) as exc:
            raise RuntimeError(f"unexpected answer from Home Assistant ({exc})") from None
        hidden = self.config.get("exclude") or []
        devices = [Device(domain, r) for r in rows]
        devices = [d for d in devices if not any(fnmatch.fnmatchcase(d.id, g) for g in hidden)]
        if domain == "climate":
            allowed = (self.config.get("climate") or {}).get("entities") or []
            devices = [d for d in devices if any(fnmatch.fnmatchcase(d.id, g) for g in allowed)]
        return devices

    @staticmethod
    def _none_found(kind, devices, where):
        names = ", ".join(sorted({d.name for d in devices if d.available})) or "none responding"
        return _text(f"Nothing was changed: no {kind} matches {where!r}. Available: {names}.", True)

    # thermostats -----------------------------------------------------------------------------
    def limits(self, d: Device) -> tuple:
        unit = "F" if (d.attr.get("max_temp") or 99) > 45 else "C"
        cfg = self.config.get("climate") or {}
        low, high = DEFAULT_LIMITS[unit]
        low, high = cfg.get("min", low), cfg.get("max", high)
        return max(low, d.attr.get("min_temp") or low), min(high, d.attr.get("max_temp") or high)

    @staticmethod
    def describe_climate(d: Device) -> str:
        if not d.available:
            return f"{d.name}: not responding"
        a = d.attr
        if d.state == "off":
            target = "off"
        elif a.get("target_temp_low") is not None:
            target = f"{d.state}, holds {_num(a['target_temp_low'])} to {_num(a['target_temp_high'])}"
        else:
            target = f"{d.state}, set to {_num(a.get('temperature'))}"
        now = f", now {_num(a['current_temperature'])}" if a.get("current_temperature") is not None else ""
        return f"{d.name}: {target}{now}"

    def _plan(self, d: Device, mode, temp, low, high, by):
        """(wanted mode, wanted setpoints) for one thermostat, or a ValueError saying why not."""
        a, effective = d.attr, mode or d.state
        if mode and mode not in (a.get("hvac_modes") or []):
            raise ValueError(f"{d.name} has no {mode} mode (it has {', '.join(a.get('hvac_modes') or [])})")
        asked = any(v is not None for v in (temp, low, high, by))
        if effective == "off":
            if asked:
                raise ValueError(f"{d.name} is off: say a mode (heat, cool or heat_cool) as well")
            return mode, {}
        if not asked:
            return mode, {}
        setpoints = {}
        if effective == "heat_cool":
            if temp is not None:
                raise ValueError(f"{d.name} holds a range ({_num(a.get('target_temp_low'))} to "
                                 f"{_num(a.get('target_temp_high'))}): ask for the low and high, or degrees warmer or cooler")
            lo = low if low is not None else a.get("target_temp_low")
            hi = high if high is not None else a.get("target_temp_high")
            if lo is None or hi is None:
                raise ValueError(f"{d.name}: say both a low and a high")
            if by is not None:
                lo, hi = lo + by, hi + by
            if lo >= hi:
                raise ValueError(f"{d.name}: the low must be below the high")
            setpoints = {"target_temp_low": _num(lo), "target_temp_high": _num(hi)}
        else:
            if low is not None or high is not None:
                raise ValueError(f"{d.name} takes one temperature in {effective} mode, not a range")
            value = temp if temp is not None else a.get("temperature")
            if value is None:
                raise ValueError(f"{d.name}: say a temperature")
            setpoints = {"temperature": _num(value + (by or 0))}
        floor, ceiling = self.limits(d)
        outside = [v for v in setpoints.values() if not floor <= v <= ceiling]
        if outside:
            raise ValueError(f"{d.name}: {outside[0]} is outside the allowed {floor} to {ceiling}")
        return mode, setpoints

    @staticmethod
    def _reads_back(d: Device, mode, setpoints) -> bool:
        if mode and d.state != mode:
            return False
        return all(d.attr.get(k) is not None and abs(d.attr[k] - v) < 0.6 for k, v in setpoints.items())

    def climate_set(self, ha, args, confirm) -> dict:
        thermostats = self.read(ha, "climate")
        if not thermostats:
            return _text("Nothing was changed: no thermostats are set up for Novak. They are listed in "
                         "gateway.yaml under house, climate, entities.", True)
        try:
            temp, low, high, by = (None if args.get(k) in (None, "") else float(args[k])
                                   for k in ("temperature", "low", "high", "change_by"))
        except (TypeError, ValueError):
            return _text("Nothing was changed: temperatures are numbers.", True)
        mode = args.get("mode") or None
        if mode is None and all(v is None for v in (temp, low, high, by)):
            return _text("Nothing was changed: say a temperature, a range, degrees warmer or cooler, or a mode.", True)
        targets, unmatched = match(thermostats, args.get("where"))
        if unmatched or not targets:          # asked for three and found two: change none and say so
            return self._none_found("thermostat", thermostats, ", ".join(unmatched) or args.get("where"))
        plans, problems, silent = [], [], []
        for d in targets:
            if not d.available:
                silent.append(d.name)
                continue
            try:
                plans.append((d, *self._plan(d, mode, temp, low, high, by)))
            except ValueError as exc:
                problems.append(str(exc))
        if problems:                          # all or nothing, so "set all three" never half happens
            return _text("Nothing was changed. " + "; ".join(problems) + ".", True)
        if not plans:
            return _text(f"Nothing was changed: not responding: {', '.join(silent)}.", True)
        if mode == "off" and (self.config.get("climate") or {}).get("off_needs_approval", True):
            names = ", ".join(d.name for d, _, _ in plans)
            verdict = confirm("Confirm: turn off heating and cooling", f"Turn off: {names}")
            if verdict != "approved":
                why = {"denied": "The person declined", "unsent": "The request could not be sent to their phone"}.get(
                    verdict, "No confirmation arrived in time")
                return _text(f"{why}, so nothing was changed.", True)
        errors = {}
        for d, new_mode, setpoints in plans:
            try:
                if new_mode and new_mode != d.state:
                    ha.call_service("climate", "set_hvac_mode", d.id, {"hvac_mode": new_mode})
                if setpoints:
                    ha.call_service("climate", "set_temperature", d.id, setpoints)
            except Exception as exc:
                errors[d.id] = str(exc)[:80]
        waiting, latest = {d.id for d, _, _ in plans if d.id not in errors}, {}
        for _ in range(READ_BACK_TRIES):
            if not waiting:
                break
            self.sleep(READ_BACK_GAP_S)
            try:
                latest = {d.id: d for d in self.read(ha, "climate")}
            except Exception:
                continue
            waiting -= {d.id for d, m, s in plans if d.id in waiting and d.id in latest
                        and self._reads_back(latest[d.id], m, s)}
        lines = []
        for d, _, _ in plans:
            if d.id in errors:
                lines.append(f"FAILED {d.name}: {errors[d.id]}")
            elif d.id in waiting:
                lines.append(f"NOT CONFIRMED {self.describe_climate(latest.get(d.id, d))}. The change was sent but "
                             "does not show yet")
            else:
                lines.append(f"Confirmed {self.describe_climate(latest[d.id])}")
        if silent:
            lines.append(f"Not changed, not responding: {', '.join(silent)}")
        return _text(". ".join(lines) + ".", error=bool(errors or waiting or silent))

    # fans -------------------------------------------------------------------------------------
    def fan_set(self, ha, args, confirm) -> dict:
        fans = self.read(ha, "fan")
        state, speed = args.get("state") or None, args.get("percentage")
        if speed is not None:
            try:
                speed = max(1, min(100, int(speed)))
            except (TypeError, ValueError):
                return _text("percentage is a number from 1 to 100.", True)
        if state not in (None, "on", "off") or (state is None and speed is None):
            return _text("Say state 'on' or 'off', or a speed.", True)
        targets, unmatched = match(fans, args.get("where"))
        ready = [d for d in targets if d.available]
        if not ready:
            return self._none_found("responding fan", fans, args.get("where"))
        def one(d):
            if state == "off":
                ha.call_service("fan", "turn_off", d.id, {})
            else:
                ha.call_service("fan", "turn_on", d.id, {"percentage": speed} if speed else {})
        what = "off" if state == "off" else ("on" + (f" at {speed}%" if speed else ""))
        return self._send(ready, one, f"Told to turn {what}", [d.name for d in targets if not d.available], unmatched)

    @staticmethod
    def _send(targets, one, verb, silent=(), unmatched=()) -> dict:
        done, failed = [], []
        for d in targets:
            try:
                one(d)
                done.append(d.name)
            except Exception as exc:
                failed.append(f"{d.name}: {str(exc)[:80]}")
        parts = [f"{verb}: {', '.join(done)}."] if done else []
        if failed:
            parts.append("Failed: " + "; ".join(failed[:3]) + ".")
        if silent:
            parts.append(f"Not responding: {', '.join(sorted(set(silent)))}.")
        if unmatched:
            parts.append(f"No match for: {', '.join(unmatched)}.")
        return _text(" ".join(parts), error=not done)

    # media ------------------------------------------------------------------------------------
    @staticmethod
    def _one_per_name(players) -> list:
        """One speaker often appears as several players, and a command sent to each would repeat it."""
        order = ("playing", "paused", "on", "idle")
        best = {}
        for d in sorted(players, key=lambda d: (order.index(d.state) if d.state in order else len(order),
                                                d.attr.get("volume_level") is None)):
            best.setdefault(_norm(d.name), d)
        return list(best.values())

    def media_set(self, ha, args, confirm) -> dict:
        action = args.get("action")
        if action not in MEDIA:
            return _text(f"action is one of: {', '.join(MEDIA)}.", True)
        players = self.read(ha, "media_player")
        words = [_norm(w) for w in re.split(r"[;,]| and ", args.get("where") or "")]
        if any(w in EVERYWHERE for w in words) and action not in ("pause", "stop"):
            return _text("Nothing was changed: only pause and stop can go to every player. Name one.", True)
        data = {}
        if action == "volume":
            try:
                pct = max(0, min(100, int(args.get("volume_pct"))))
            except (TypeError, ValueError):
                return _text("volume needs volume_pct from 0 to 100.", True)
            ceiling = (self.config.get("media") or {}).get("max_volume_pct", DEFAULT_MAX_VOLUME)
            if pct > ceiling:
                return _text(f"Nothing was changed: {pct}% is above the allowed {ceiling}%.", True)
            data = {"volume_level": pct / 100}
        elif action in ("mute", "unmute"):
            data = {"is_volume_muted": action == "mute"}
        targets, unmatched = match(players, args.get("where"))
        service, bits, states = MEDIA[action]
        able = [d for d in targets if d.available and (d.attr.get("supported_features") or 0) & bits
                and (states is None or d.state in states)]
        able = self._one_per_name(able)
        if not able:
            seen = ", ".join(sorted({f"{d.name} ({d.state})" for d in targets if d.available})) or "none responding"
            if targets:
                return _text(f"Nothing was changed: nothing there can {action.replace('_', ' ')} now. Found: {seen}.", True)
            return self._none_found("player", players, args.get("where"))
        if action in ("next", "previous") and len(able) > 1:
            return _text(f"Nothing was changed: say which one of: {', '.join(d.name for d in able)}.", True)
        return self._send(able, lambda d: ha.call_service("media_player", service, d.id, data),
                          f"Told to {action.replace('_', ' ')}", unmatched=unmatched)

    # scenes -----------------------------------------------------------------------------------
    def scene_run(self, ha, args, confirm) -> dict:
        scenes = self.read(ha, "scene")
        if not scenes:
            return _text("Nothing was changed: Home Assistant has no scenes.", True)
        name = _norm(args.get("name"))
        found = [d for d in scenes if name == _norm(d.name)] or [d for d in scenes if name and name in _norm(d.name)]
        if len(found) != 1:
            names = ", ".join(sorted(d.name for d in (found or scenes))[:MAX_SHOWN])
            return _text(f"Nothing was run: say which scene. {names}.", True)
        scene = found[0]
        members = scene.attr.get("entity_id") or []
        others = sorted({m.split(".", 1)[0] for m in members} - SAFE_SCENE_DOMAINS)
        if others or not members:
            why = f"it also changes: {', '.join(others)}" if others else "it does not list what it changes"
            verdict = confirm(f"Confirm scene: {scene.name}", f"Run '{scene.name}'? {why}.")
            if verdict != "approved":
                said = {"denied": "The person declined", "unsent": "The request could not be sent to their phone"}.get(
                    verdict, "No confirmation arrived in time")
                return _text(f"{said}, so the scene was not run.", True)
        return self._send([scene], lambda d: ha.call_service("scene", "turn_on", d.id, {}), "Told to run")

    # reading ----------------------------------------------------------------------------------
    def state(self, ha, what: str, where) -> dict:
        domain = {"climate": "climate", "fans": "fan", "media": "media_player", "scenes": "scene"}[what]
        devices = self.read(ha, domain)
        if where:
            devices = match(devices, where)[0]
        if not devices:
            return _text(f"No {what} found" + (f" for {where!r}" if where else " that Novak may see") + ".", True)
        if what == "climate":
            lines = [self.describe_climate(d) for d in devices]
        elif what == "fans":
            lines = [f"{d.name}: " + (d.state if d.available else "not responding")
                     + (f" {d.attr['percentage']}%" if d.state == "on" and d.attr.get("percentage") else "") for d in devices]
        elif what == "media":
            live = self._one_per_name([d for d in devices if d.available])
            lines = [f"{d.name}: {d.state}" + (f", volume {round(d.attr['volume_level'] * 100)}%"
                     if d.attr.get("volume_level") is not None else "")
                     + (f", '{str(d.attr['media_title'])[:60]}'" if d.state == "playing" and d.attr.get("media_title") else "")
                     for d in live] or ["Nothing is responding."]
        else:
            lines = [d.name for d in devices]
        more = f"\n(and {len(lines) - MAX_SHOWN} more)" if len(lines) > MAX_SHOWN else ""
        return _text("\n".join(lines[:MAX_SHOWN]) + more)

    def call(self, ha, tool: str, args: dict, confirm) -> dict:
        return getattr(self, tool)(ha, args or {}, confirm)
