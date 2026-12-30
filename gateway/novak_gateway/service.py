"""The gateway's logic, independent of HTTP: what a caller sees and may do."""
import fnmatch
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from . import directory, guard as guard_mod, notify as notify_mod, slim, status
from .auth import Identity
from .changes import Changes
from .hostactions import HostActions
from .signin import Shared as SigninShared, SignIn, default_http
from .house import ALIAS as HOUSE_ALIAS, READ_ONLY as HOUSE_READS, House
from .profile import Profile, SEP as PROFILE_SEP, TOOL as PROFILE_TOOL
from .tasks import ALIAS as TASKS_ALIAS, Tasks
from .homeassistant import HAClient
from .keyuse import KeyUse
from .mail import ALIAS as MAIL_ALIAS, CHANGES as MAIL_CHANGES, DRAFT_TOOL as MAIL_DRAFT, Mail, MailFlowClient
from .mcp import MCPError, Upstream
from .policy import classify, relaxed, strict_kind
from . import web as web_mod
from .web import ALIAS as WEB_ALIAS, Web

SEP = "__"

# What a caller is told when nothing was changed, by the verdict on the request.
NOT_DONE = {
    "denied": "The person declined, so nothing was changed.",
    "expired": "No confirmation arrived in time, so nothing was changed. Ask them to confirm on their phone and try again.",
    "unsent": "The request could not be sent to the person's phone, so nothing was changed. Tell them the "
              "notification is not working; asking again will not help until it is fixed.",
}
TOOLS_TTL_S = 60
DOWN_TTL_S = 30          # a service that just failed is not tried again on every chat
PROTOCOL = "2025-03-26"


def text_result(message: str, error=False) -> dict:
    return {"content": [{"type": "text", "text": message}], "isError": error}


class Gateway:
    def __init__(self, registry_dir, audit, approvals, public_url, env=os.environ,
                 notifier=notify_mod.send, upstream_factory=Upstream, clock=time.time,
                 helper_reader=notify_mod.read_state, helper_poll_s=1.5, publisher=notify_mod._post,
                 ha_factory=HAClient, mail_factory=MailFlowClient, informer=notify_mod.inform,
                 signin_http=default_http):
        self.registry_dir = Path(registry_dir)
        self.audit, self.approvals = audit, approvals
        self.public_url, self.env, self.notifier = public_url.rstrip("/"), env, notifier
        self.upstream_factory, self.clock = upstream_factory, clock
        self.helper_reader, self.helper_poll_s, self.publisher = helper_reader, helper_poll_s, publisher
        self._dir = directory.load(self.registry_dir)
        self._upstreams: dict[str, Upstream] = {}
        self._tools: dict[str, tuple[float, list]] = {}
        self.ha_factory = ha_factory
        self.informer = informer
        self.signin_http, self._signin_shared = signin_http, SigninShared()
        self.mail_factory = mail_factory
        self._down: dict[str, tuple[float, str]] = {}
        self.mail = Mail(self)
        self.web = Web(self)
        self.guard = guard_mod.Guard(approvals.db, approvals.lock, lambda: self.clock())
        self.house = House(self)
        self.tasks = Tasks(self)
        self.profile = Profile(self)
        self.host = HostActions(self)
        self.changes = Changes(self)
        self.usage = KeyUse(approvals.db, approvals.lock, lambda: self.clock())

    # configuration ------------------------------------------------------------
    @property
    def dir(self) -> directory.Directory:
        if directory.mtimes(self.registry_dir) != self._dir.loaded_mtimes:
            try:
                self._dir = directory.load(self.registry_dir)
                self._upstreams.clear()
                self._tools.clear()
                self._down.clear()
            except Exception:
                # Keep serving the last good configuration, but not its keys: a broken file elsewhere must
                # not keep a revoked key working (decision #89).
                self._dir.keys = directory.load_keys(self.registry_dir / "keys.yaml")[0]
        return self._dir

    def _upstream(self, entry) -> Upstream:
        url = entry.url
        if entry.url_env:
            url = self.env.get(entry.url_env, "")
            if not url or url in ("set-in-keychain", "EDIT-ME", "changeme"):
                raise MCPError(f"the address of {entry.name} ({entry.url_env}) is not set")
        key = f"{entry.name}|{url}"
        if key not in self._upstreams:
            token = self.env.get(entry.token_env) if entry.token_env else None
            if entry.token_env and (not token or token in ("set-in-keychain", "EDIT-ME", "changeme")):
                raise MCPError(f"the credential for {entry.name} ({entry.token_env}) is not set")
            self._upstreams[key] = self.upstream_factory(url, token)
        return self._upstreams[key]

    # tools --------------------------------------------------------------------
    def _entry_tools(self, entry) -> list[dict]:
        cached = self._tools.get(entry.name)
        if cached and self.clock() - cached[0] < TOOLS_TTL_S:
            return cached[1]
        down = self._down.get(entry.name)
        if down and self.clock() - down[0] < DOWN_TTL_S:
            raise MCPError(down[1])
        try:
            tools = self._upstream(entry).call("tools/list")["tools"]
        except Exception as exc:
            self._down[entry.name] = (self.clock(), str(exc))
            raise
        self._down.pop(entry.name, None)
        self._tools[entry.name] = (self.clock(), tools)
        return tools

    def _kind(self, entry, tool, args=None) -> str:
        kind = classify(tool, (self.dir.settings.get("tool_overrides") or {}).get(entry.name))
        rule = ((self.dir.settings.get("arg_rules") or {}).get(entry.name) or {}).get(tool)
        if kind == "destructive" and rule and relaxed(rule, args):
            return rule.get("to", "modify")
        return kind

    def list_tools(self, identity) -> list[dict]:
        out, down = [], []
        for entry in self._entries(identity):
            try:
                tools = self._entry_tools(entry)
            except Exception as exc:
                self.audit.record(identity, entry.name, "tools/list", "read", "error", exc)
                if self._concerns(identity, entry):
                    down.append(entry.name)
                continue          # one dead backend must not hide the others
            for t in tools:
                if not directory.tool_allowed(self.dir.settings.get("tool_filters"), entry.name, t["name"]):
                    continue
                kind = self._kind(entry, t["name"])
                if identity.kind == "household" and kind == "destructive":
                    continue      # nobody to confirm it: not offered at all
                if self._reads_mail(identity) and kind != "read":
                    continue      # a connection that reads mail cannot change anything
                if self.dir.settings.get("slim_tools", True):
                    t = slim.slim_tool(t, entry_name=entry.name, rules=self.dir.settings.get("tool_params"),
                                       description_max=int(self.dir.settings.get("description_max") or 240))
                out.append({**t, "name": f"{entry.alias}{SEP}{t['name']}",
                            "description": f"[{entry.name}] {t.get('description') or ''}".strip()})
        if self._house_entry(identity):
            out += [t for t in self.house.tools()
                    if not self._reads_mail(identity) or t["name"].partition(SEP)[2] in HOUSE_READS]
        if self._tasks_entry(identity):
            out += self.tasks.tools()
        if self._profile_alias(identity):
            out += self.profile.tools(identity)
        if self._mail_client(identity):
            out += self.mail.tools()
        if self._web_key(identity):
            out += self.web.tools()
        if identity.role:
            out = [t for t in out if self._role_allows(identity, t["name"])]
        if identity.tools:
            out = [t for t in out if self._tool_wanted(identity, t["name"])]
        if down:                                  # added after the filter: a narrowed connection must hear it too
            out.append(status.notice_tool(down))
        return out

    @staticmethod
    def _concerns(identity, entry) -> bool:
        """Whether this connection would have used the entry, so its being down matters here."""
        if not identity.tools:
            return True
        wanted = [g.partition(SEP)[0] for g in identity.tools if SEP in g]
        if entry.name.startswith("tududi") and TASKS_ALIAS in wanted:
            return True
        return any(a != "*" and fnmatch.fnmatchcase(entry.alias, a) for a in wanted)

    def _web_key(self, identity) -> str:
        """Web search is opt-in per connection: `X-Novak-Tools` must name `web__`. A catch-all or no list
        does not count, and a connection that reads mail never searches (decision #85)."""
        if self._reads_mail(identity) or not any(g.startswith(WEB_ALIAS + SEP) for g in identity.tools or ()):
            return ""
        if identity.scope and not any(fnmatch.fnmatchcase(WEB_ALIAS, g) for g in identity.scope):
            return ""
        return self.web.key_for(identity)

    @staticmethod
    def _tool_wanted(identity, namespaced: str) -> bool:
        return not identity.tools or any(fnmatch.fnmatchcase(namespaced, g) for g in identity.tools)

    @staticmethod
    def _reads_mail(identity) -> bool:
        """The connection asked for mail by name. Mail is text anyone can send, so such a connection may only
        read: nothing it is told to do by a message can be carried out (decision #82)."""
        return MAIL_ALIAS in (identity.scope or ())

    def _mail_client(self, identity):
        """The person's mail client, only on a connection that names `mail` in its scope."""
        return self.mail.client_for(identity) if self._reads_mail(identity) else None

    def _house_entry(self, identity):
        """Where the lean house tools run for this caller, if they may use them (the config names them
        and the connection's scope has not narrowed `house` away)."""
        entry = self.house.backend_for(identity)
        if entry and identity.scope and not any(fnmatch.fnmatchcase(HOUSE_ALIAS, g) for g in identity.scope):
            return None
        return entry

    def _tasks_entry(self, identity):
        """The person's Tududi entry for the lean tasks snapshot, unless the scope has narrowed it away."""
        entry = self.tasks.entry_for(identity)
        if entry and identity.scope and not any(fnmatch.fnmatchcase(g, TASKS_ALIAS) or fnmatch.fnmatchcase(entry.name, g) for g in identity.scope):
            return None
        return entry

    def _profile_alias(self, identity):
        """The person's own profile tool alias, unless the connection's scope has narrowed it away."""
        alias = self.profile.alias(identity)
        if alias and identity.scope and not any(fnmatch.fnmatchcase(g, "profile") or fnmatch.fnmatchcase(alias, g) for g in identity.scope):
            return None
        return alias

    def _entries(self, identity):
        """What this caller may use, narrowed to the connection's scope when it names one."""
        entries = self.dir.entries_for(identity.person)
        if identity.scope:
            entries = [e for e in entries if any(fnmatch.fnmatchcase(e.name, g) for g in identity.scope)]
        if identity.role:                       # one it may not use is not even contacted
            entries = [e for e in entries if identity.role.allows_entry(e.name)]
        return entries

    def _role_allows(self, identity, namespaced: str, args=None) -> bool:
        """Whether an issued key's role lets this tool be offered or called. Anything it cannot place is
        refused (decision #89)."""
        role = identity.role
        if not role:
            return True
        alias, _, tool = namespaced.partition(SEP)
        if alias == HOUSE_ALIAS:
            return role.allows_builtin("house", "read" if tool in HOUSE_READS else "modify")
        if alias == MAIL_ALIAS and tool == MAIL_DRAFT:
            return role.allows_builtin("mail", "append")
        if alias == MAIL_ALIAS and tool in MAIL_CHANGES:
            return role.allows_builtin("mail", "modify")
        if alias in (TASKS_ALIAS, MAIL_ALIAS, WEB_ALIAS):
            return role.allows_builtin({TASKS_ALIAS: "tasks", MAIL_ALIAS: "mail", WEB_ALIAS: "web"}[alias], "read")
        if namespaced == f"{identity.name}{PROFILE_SEP}{PROFILE_TOOL}":
            return role.allows_builtin("profile", "read")
        entry, tool = self._resolve(identity, namespaced)
        if not entry or not role.allows_tool(namespaced):
            return False
        overrides = (self.dir.settings.get("tool_overrides") or {}).get(entry.name)
        return role.allows_action(strict_kind(tool, self._kind(entry, tool, args), overrides))

    def _resolve(self, identity, namespaced: str):
        alias, _, tool = namespaced.partition(SEP)
        for entry in self._entries(identity):
            if entry.alias == alias and tool:
                return entry, tool
        return None, None

    def _call_house(self, identity, namespaced: str, args: dict) -> dict:
        t0 = self.clock()
        entry = self._house_entry(identity)
        tool = namespaced.partition(SEP)[2]
        if not entry or not self._tool_wanted(identity, namespaced):
            self.audit.record(identity, None, namespaced, None, "denied", "not one of this caller's tools", args=args)
            return text_result(f"Unknown tool '{namespaced}'.", True)
        decision = ["allowed"]

        def confirm(title, summary):
            verdict = self._confirm(identity, SimpleNamespace(name=HOUSE_ALIAS), tool, args, title, summary)
            decision[0] = verdict
            return verdict
        try:
            result, kind = self.house.call(entry, tool, args or {}, confirm)
            outcome = "error" if result.get("isError") else "ok"
        except Exception as exc:
            result, kind, outcome = text_result(status.unavailable("Home Assistant"), True), "read", f"error: {exc}"
        self.audit.record(identity, HOUSE_ALIAS, tool, kind, decision[0], outcome, (self.clock() - t0) * 1000, args)
        return result

    def _call_tasks(self, identity, namespaced: str, args: dict) -> dict:
        t0 = self.clock()
        entry = self._tasks_entry(identity)
        tool = namespaced.partition(SEP)[2]
        if not entry or not self._tool_wanted(identity, namespaced):
            self.audit.record(identity, None, namespaced, None, "denied", "not one of this caller's tools", args=args)
            return text_result(f"Unknown tool '{namespaced}'.", True)
        try:
            result, kind = self.tasks.call(entry, tool, args or {})
            outcome = "error" if result.get("isError") else "ok"
        except Exception as exc:
            result, kind, outcome = text_result(status.unavailable(status.label(entry.name)), True), "read", f"error: {exc}"
        self.audit.record(identity, TASKS_ALIAS, tool, kind, "allowed", outcome, (self.clock() - t0) * 1000, args)
        return result

    def _call_profile(self, identity, namespaced: str) -> dict:
        t0 = self.clock()
        alias = self._profile_alias(identity)
        if not alias or namespaced != f"{alias}{PROFILE_SEP}{PROFILE_TOOL}" or not self._tool_wanted(identity, namespaced):
            self.audit.record(identity, None, namespaced, None, "denied", "not one of this caller's tools")
            return text_result(f"Unknown tool '{namespaced}'.", True)
        try:
            result, outcome = self.profile.call(identity), "ok"
        except OSError as exc:
            result, outcome = text_result(f"Could not read the profile: {exc}", True), f"error: {exc}"
        self.audit.record(identity, alias, PROFILE_TOOL, "read", "allowed", outcome, (self.clock() - t0) * 1000)
        return result

    def _call_mail(self, identity, namespaced: str, args: dict) -> dict:
        t0 = self.clock()
        client = self._mail_client(identity)
        tool = namespaced.partition(SEP)[2]
        if not client or not self._tool_wanted(identity, namespaced):
            self.audit.record(identity, None, namespaced, None, "denied", "not one of this caller's tools", args=args)
            return text_result(f"Unknown tool '{namespaced}'.", True)
        kind = "append" if tool == MAIL_DRAFT else "modify" if tool in MAIL_CHANGES else "read"
        decision = "allowed"
        try:
            try:
                asked = self.mail.held(client, identity.name, tool, args or {})
            except ValueError as exc:
                return text_result(str(exc), True)
            if asked:
                decision = self._confirm(identity, SimpleNamespace(name=MAIL_ALIAS), tool, asked,
                                         f"Mail: {asked['action']}"[:120], "; ".join(asked["messages"])[:600])
                if decision != "approved":
                    self.audit.record(identity, MAIL_ALIAS, tool, kind, decision, ms=(self.clock() - t0) * 1000, args=args)
                    return text_result(NOT_DONE[decision].replace(
                        " Ask them to confirm on their phone and try again.", ""), True)
            result = self.mail.call(client, identity.name, tool, args)
            outcome = "error" if result.get("isError") else "ok"
        except Exception as exc:
            result, outcome = text_result(f"{status.unavailable('mail')} ({exc})", True), f"error: {exc}"
        self.audit.record(identity, MAIL_ALIAS, tool, kind, decision, outcome, (self.clock() - t0) * 1000, args)
        return result

    def _call_web(self, identity, namespaced: str, args: dict) -> dict:
        t0 = self.clock()
        key = self._web_key(identity)
        tool = namespaced.partition(SEP)[2]
        if not key or not self._tool_wanted(identity, namespaced):
            self.audit.record(identity, None, namespaced, None, "denied", "not one of this caller's tools", args=args)
            return text_result(f"Unknown tool '{namespaced}'.", True)
        if self.guard.searched_this_message(identity):
            self.audit.record(identity, WEB_ALIAS, tool, "read", "denied", "second search for one message", args=args)
            return text_result(guard_mod.ONE_SEARCH, True)
        result = self.web.call(key, identity.name, tool, args)
        if web_mod.holds_results(result):
            self.guard.mark(identity)          # before the model can read a word of them
        outcome = "error: " + result["content"][0]["text"] if result.get("isError") else "ok"
        self.audit.record(identity, WEB_ALIAS, tool, "read", "allowed", outcome, (self.clock() - t0) * 1000, args)
        return result

    def call_tool(self, identity, namespaced: str, args: dict) -> dict:
        t0 = self.clock()
        if namespaced == status.TOOL:                 # calling the notice just repeats it
            down = [e.name for e in self._entries(identity) if e.name in self._down and self._concerns(identity, e)]
            return text_result(status.notice_tool(down)["description"] if down else "Every service has recovered.")
        if namespaced.startswith(WEB_ALIAS + SEP) and self._role_allows(identity, namespaced):
            return self._call_web(identity, namespaced, args)
        if not self._role_allows(identity, namespaced, args):      # first: before anything is read or asked
            self.audit.record(identity, None, namespaced, None, "denied", "outside this key's role", args=args)
            return text_result(f"This key's role does not allow '{namespaced}'. Nothing was done.", True)
        after_search = False
        if self.guard.blocked(identity):              # before anything that reads or changes (decision #86)
            # A role may let an agent go on after a search: reads run, and an entry's changes ask the phone first
            # (decision #103). The gateway's own tools (mail, house, tasks, profile) are still refused.
            own = namespaced.partition(SEP)[0] in (MAIL_ALIAS, HOUSE_ALIAS, TASKS_ALIAS) \
                or namespaced.endswith(PROFILE_SEP + PROFILE_TOOL)
            if not (identity.role and identity.role.after_search == "approve") or own:
                self.audit.record(identity, None, namespaced, None, "denied", "the chat holds web results", args=args)
                return text_result(guard_mod.REFUSED, True)
            after_search = True
        if namespaced.startswith(MAIL_ALIAS + SEP):
            return self._call_mail(identity, namespaced, args)
        if self._reads_mail(identity) and namespaced.startswith(HOUSE_ALIAS + SEP) \
                and namespaced.partition(SEP)[2] not in HOUSE_READS:
            self.audit.record(identity, HOUSE_ALIAS, namespaced.partition(SEP)[2], "modify", "denied",
                              "mail connection is read only", args=args)
            return text_result("This connection reads mail, so it cannot change anything.", True)
        if identity.kind == "person" and identity.name and namespaced.startswith(identity.name + PROFILE_SEP) \
                and namespaced.endswith(PROFILE_SEP + PROFILE_TOOL):
            return self._call_profile(identity, namespaced)
        if namespaced.startswith(TASKS_ALIAS + SEP):
            return self._call_tasks(identity, namespaced, args)
        if namespaced.startswith(HOUSE_ALIAS + SEP):
            return self._call_house(identity, namespaced, args)
        entry, tool = self._resolve(identity, namespaced)
        if not entry or not self._tool_wanted(identity, namespaced):
            self.audit.record(identity, None, namespaced, None, "denied", "not one of this caller's tools", args=args)
            return text_result(f"Unknown tool '{namespaced}'.", True)
        if not directory.tool_allowed(self.dir.settings.get("tool_filters"), entry.name, tool):
            self.audit.record(identity, entry.name, tool, None, "denied", "not offered", args=args)
            return text_result(f"Unknown tool '{namespaced}'.", True)
        kind = self._kind(entry, tool, args)
        if self._reads_mail(identity) and kind != "read":
            self.audit.record(identity, entry.name, tool, kind, "denied", "mail connection is read only", args=args)
            return text_result("This connection reads mail, so it cannot change anything.", True)
        if kind in self.dir.settings.get("confirm", ["destructive"]) or (after_search and kind != "read"):
            if identity.kind == "household":
                self.audit.record(identity, entry.name, tool, kind, "denied", "household cannot confirm", args=args)
                return text_result("This removes something and needs a signed-in person to confirm it.", True)
            waiting = self.approvals.find_queued(identity.name, entry.name, tool, args)
            if waiting:
                return text_result(self._queued_text(waiting["queued_until"], again=True))
            park = self._queue_plan(identity, entry, tool, args)
            note = {"title": f"Confirm after a web search: {tool.replace('_', ' ')}",
                    "summary": f"{entry.name}: {tool}. A web search ran in this session, so it asks first. Tap to review."} \
                if after_search else {}
            verdict = self._confirm(identity, entry, tool, args, park=park, **note)
            if verdict == "queued":
                self.audit.record(identity, entry.name, tool, kind, "queued", ms=(self.clock() - t0) * 1000, args=args)
                return text_result(self._queued_text(int(self.clock() + park["hours"] * 3600)))
            if verdict != "approved":
                self.audit.record(identity, entry.name, tool, kind, verdict, ms=(self.clock() - t0) * 1000, args=args)
                return text_result(NOT_DONE[verdict], True)
            decision = "approved"
        else:
            decision = "allowed"
        try:
            result = self._upstream(entry).call("tools/call", {"name": tool, "arguments": args or {}})
            outcome = "error" if result.get("isError") else "ok"
        except Exception as exc:
            result, outcome = text_result(f"{status.unavailable(status.label(entry.name))} ({exc})", True), f"error: {exc}"
        self.audit.record(identity, entry.name, tool, kind, decision, outcome,
                          (self.clock() - t0) * 1000, args)
        return result

    def _confirm(self, identity, entry, tool, args, title=None, summary=None, park=None) -> str:
        pending = self.approvals.create(identity.name, entry.name, tool, args)
        review = self.signin()
        url = f"{review.base if review else self.public_url}/approve/{pending['token']}"
        person = identity.person
        try:
            groups = self.dir.settings.get("notify_groups") or {}
            buttons = bool(self.dir.settings.get("approval_helper"))
            page = self.dir.settings.get("approval_page") or ""

            def channel(cfg):
                cfg = notify_mod.expand(cfg, groups)
                if cfg.get("kind") == "ha":
                    return {**cfg, "link": not buttons, "page": page}
                if cfg.get("kind") == "supernotify":
                    return {**cfg, "page": page}              # Supernotify always carries buttons
                if cfg.get("kind") == "ntfy":
                    base = self.env.get("GATEWAY_APPROVAL_URL", "").rstrip("/")
                    return {**cfg, "token": self.env.get("GATEWAY_NTFY_TOKEN", ""),
                            "buttons_url": f"{base}/decide/{pending['token']}" if base else ""}
                return cfg
            sent = self.notifier(channel(person.notify if person else {}),
                                 channel(self.dir.settings.get("notify_default") or {}),
                                 self.env.get("GATEWAY_HA_URL", ""), self.env.get("GATEWAY_HA_TOKEN", ""),
                                 title or f"Confirm: {tool.replace('_', ' ')}", summary or f"{entry.name}: {tool}. Tap to review.", url)
        except Exception as exc:
            sent = f"notification failed: {exc}"
        self.audit.record(identity, entry.name, tool, "destructive", "held", sent)
        if sent.startswith(("notification failed", "no notification channel", "unknown notification kind")):
            # Nobody has been asked, so waiting would only keep the caller (and a model) hanging for nothing.
            self.approvals.decide_unsent(pending["id"])
            return "unsent"
        timeout = float(self.dir.settings.get("confirm_timeout_s", 180))
        helper = self.dir.settings.get("approval_helper")
        have_ha = bool(self.env.get("GATEWAY_HA_URL") and self.env.get("GATEWAY_HA_TOKEN"))
        if helper and have_ha:
            threading.Thread(target=self._watch_helper, args=(pending, helper, timeout), daemon=True).start()
        shown = self.dir.settings.get("pending_helper") if have_ha else ""
        if shown:
            self._show_pending(shown, pending, notify_mod.describe(entry.name, tool, args))
        try:
            return self.approvals.wait(pending["id"], timeout, park)
        finally:
            if shown:
                self._clear_pending(shown, pending)

    def signin(self):
        """Pocket ID sign-in for the review page, or None when `signin:` is not set up. The page lives on the
        approval address when there is one, so it works away from the tailnet."""
        base = (self.env.get("GATEWAY_APPROVAL_URL", "") or self.public_url).rstrip("/")
        s = SignIn(self.dir.settings.get("signin") or {}, self.env, base, self._signin_shared, self.dir.find_person,
                   self.signin_http, self.clock, self.dir.settings.get("username_claim", "preferred_username"))
        return s if s.configured else None

    # Queued requests ----------------------------------------------------------
    def _queue_plan(self, identity, entry, tool, args):
        """If an unanswered request for this call may wait for a later yes: {"fingerprint", "hours"}, else
        None. It may wait only when `queue.checks` in gateway.yaml says how to read the item back, the item
        can be read now, and the person has fewer than `max_waiting` waiting already."""
        cfg = self.dir.settings.get("queue") or {}
        check = self._queue_check(entry.name, tool)
        if not check or identity.kind != "person" or not cfg.get("hours"):
            return None
        if self.approvals.queued_count(identity.name) >= int(cfg.get("max_waiting", 10)):
            return None
        fingerprint = self._fingerprint(entry, check, args)
        return {"fingerprint": fingerprint, "hours": float(cfg["hours"])} if fingerprint else None

    def _queue_check(self, entry_name, tool):
        for check in (self.dir.settings.get("queue") or {}).get("checks") or []:
            if fnmatch.fnmatchcase(entry_name, check.get("entries", "")) and tool in (check.get("tools") or []):
                return check
        return None

    def _fingerprint(self, entry, check, args):
        """A hash of what the item looks like now, or None if it cannot be read (then nothing is queued, or
        run: a request that cannot be checked is not acted on later)."""
        read = check.get("read") or {}
        try:
            wanted = {k: (args or {}).get(v[1:-1]) if isinstance(v, str) and v.startswith("{") and v.endswith("}") else v
                      for k, v in (read.get("args") or {}).items()}
            if any(v is None for v in wanted.values()):
                return None
            result = self._upstream(entry).call("tools/call", {"name": read["tool"], "arguments": wanted})
        except Exception:
            return None
        if result.get("isError"):
            return None
        text = "".join(c.get("text", "") for c in result.get("content") or [] if isinstance(c, dict))
        return hashlib.sha256(text.encode()).hexdigest() if text else None

    def _queued_text(self, until, again=False) -> str:
        hours = max(1, round((until - self.clock()) / 3600))
        return (("This is already waiting for the person's yes. " if again else "The person has not answered yet. ")
                + f"Nothing has been changed. It stays open for about {hours} hours; if they approve and the item "
                "is unchanged by then, it will be done and they will be told. Do not ask again.")

    def decide(self, aid, approve: bool) -> bool:
        """Records a yes or no. A yes to a queued request runs it now, in the background."""
        prior = self.approvals.settle(aid, approve)
        if prior == "queued" and approve:
            threading.Thread(target=self.run_queued, args=(aid,), daemon=True).start()
        return prior is not None

    def run_queued(self, aid):
        """The person said yes after the caller stopped waiting. Runs the call once, if the item is still as
        it was and the person may still do it, and tells them what happened either way."""
        if not self.approvals.claim(aid):
            return
        row = self.approvals.get(aid)
        person = self.dir.people.get(row["person"])
        entry = self.dir.entries.get(row["entry"])
        args = json.loads(row["args"] or "{}")
        identity = Identity("person", row["person"], "approval", person)
        t0 = self.clock()
        what = notify_mod.describe(row["entry"], row["tool"], args)
        if not person or not entry or entry.name not in person.entries or not directory.tool_allowed(
                self.dir.settings.get("tool_filters"), entry.name, row["tool"]):
            outcome = "skipped: this is no longer something that person can do"
        else:
            check = self._queue_check(entry.name, row["tool"])
            now = self._fingerprint(entry, check, args) if check else None
            if now != row["fingerprint"]:
                outcome = "skipped: the item changed or is gone since it was asked for"
            else:
                try:
                    result = self._upstream(entry).call("tools/call", {"name": row["tool"], "arguments": args})
                    outcome = "failed: " + "".join(c.get("text", "") for c in result.get("content") or [])[:200] \
                        if result.get("isError") else "done"
                except Exception as exc:
                    outcome = f"failed: {exc}"
        self.approvals.finish(aid, outcome)
        self.audit.record(identity, row["entry"], row["tool"], "destructive", "approved", outcome,
                          (self.clock() - t0) * 1000, args)
        say = {"done": "Done.", }.get(outcome, outcome[0].upper() + outcome[1:] + ".")
        try:
            self.informer((person.notify if person else {}) and self._inform_cfg(person.notify),
                          self._inform_cfg(self.dir.settings.get("notify_default") or {}),
                          self.env.get("GATEWAY_HA_URL", ""), self.env.get("GATEWAY_HA_TOKEN", ""),
                          "Approved request: " + ("done" if outcome == "done" else "not done"), f"{what}. {say}")
        except Exception as exc:
            self.audit.record(identity, row["entry"], row["tool"], "destructive", "approved", f"result not sent: {exc}")

    def _inform_cfg(self, cfg):
        cfg = notify_mod.expand(cfg, self.dir.settings.get("notify_groups") or {})
        return {**cfg, "token": self.env.get("GATEWAY_NTFY_TOKEN", "")} if cfg.get("kind") == "ntfy" else cfg

    def _set_helper(self, entity, value):
        self.publisher(self.env["GATEWAY_HA_URL"], self.env["GATEWAY_HA_TOKEN"], "/api/services/input_text/set_value",
                       {"entity_id": entity, "value": value})

    def _show_pending(self, entity, pending, text):
        """What the approvals page in Home Assistant shows. Best effort: the notification
        buttons work without it."""
        try:
            self._set_helper(entity, notify_mod.pending_value(pending["token"], pending["person"], text))
        except Exception:
            pass

    def _clear_pending(self, entity, pending):
        try:
            current = self.helper_reader(self.env["GATEWAY_HA_URL"], self.env["GATEWAY_HA_TOKEN"], entity)
            if not current or pending["token"] in current:      # leave a newer request's text alone
                self._set_helper(entity, "")
        except Exception:
            pass

    def _watch_helper(self, pending, entity, timeout):
        """A button on the notification lands in a Home Assistant helper (an automation
        writes the action id there); read it until this approval is decided or expires.
        Only an action carrying THIS approval's token counts, and a decision is final."""
        deadline = self.clock() + timeout
        want = re.compile(r"NOVAK_(APPROVE|DENY)_(.+)")
        while self.clock() < deadline:
            time.sleep(self.helper_poll_s)
            current = self.approvals.get(pending["id"])
            if not current or current["status"] != "pending":
                return
            try:
                state = self.helper_reader(self.env["GATEWAY_HA_URL"], self.env["GATEWAY_HA_TOKEN"], entity)
            except Exception:
                continue
            m = want.fullmatch(state or "")
            if m and m.group(2) == pending["token"]:
                self.approvals.decide(pending["id"], m.group(1) == "APPROVE")
                return

    # JSON-RPC -----------------------------------------------------------------
    def instructions(self, identity) -> str:
        who = "the household (shared, read and add only)" if identity.kind == "household" else identity.name
        return (f"You are acting for {who}. Tool names are prefixed with the service they belong to. "
                "Adding things is immediate. Anything that removes something is held until the person "
                "confirms it on their phone, so say you have asked and wait for the result.")

    def handle(self, identity, msg: dict):
        """One JSON-RPC message. Returns a response dict, or None for notifications."""
        method, mid = msg.get("method"), msg.get("id")
        if identity.key_id:
            self.usage.seen(identity.key_id)
        if mid is None:
            return None
        def ok(result): return {"jsonrpc": "2.0", "id": mid, "result": result}
        def err(code, text): return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": text}}
        if method == "initialize":
            return ok({"protocolVersion": PROTOCOL, "capabilities": {"tools": {"listChanged": False}},
                       "serverInfo": {"name": "novak-gateway", "version": "1"},
                       "instructions": self.instructions(identity)})
        if method == "ping":
            return ok({})
        if method == "tools/list":
            return ok({"tools": self.list_tools(identity)})
        if method == "tools/call":
            p = msg.get("params") or {}
            if not p.get("name"):
                return err(-32602, "tools/call needs a name")
            return ok(self.call_tool(identity, p["name"], p.get("arguments") or {}))
        if method in ("resources/list", "prompts/list"):
            return ok({method.split("/")[0]: []})
        return err(-32601, f"method not found: {method}")
