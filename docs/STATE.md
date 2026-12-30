# Where this got to

Working notes for the current deployment. Delete this once the stack has run a
while unattended with nothing below it worth flagging; see "On this file's own
exit condition" below for why it has not been yet.

**Rewritten 2026-12-29**, covering decisions #74 to #102. "What is true right now", "Built since the last
version" and "Verified live, and not" were checked against the running host that day (container list,
versions, settings and engine configuration read from it). "Decided, not built" was brought up to date.
"Open VERIFY items" and "Traps already hit" are older and were not re-checked, except where a line says so.
The previous full rewrite was 2026-10-24 (decisions #55 to #73). Earlier versions are in git history.

**On this file's own exit condition:** Spire has run daily for months, but the engine changed from Ollama to
Keyhole on 2026-12-27, and the approvals work below (ntfy, queued approvals, the signed-in review page) is days
old and has had one or two real runs each, not the daily use that turns "verified once" into "trusted". A
deliberate power-cut test has not been repeated on the current stack (decision #37 was on the Ollama setup).
The file can go when nothing under Open VERIFY is open and the newest decisions have lived through a few weeks.

## What is true right now

- **Spire (Unraid, AMD RDNA4, 16 GB VRAM, about 62 GB RAM) is the sole production host.** Ten Novak containers
  run: the Keyhole engine (`novak-keyhole-engine`) and its key proxy (`novak-accessproxy`), the router,
  Open WebUI, Hindsight, the gateway, ingest and its speech-to-text container, Hermes, and the memory proxy
  (`novak-memproxy`). `NOVAK_SERVICES` in `.env` names what starts (decision #94). **Not running there:** the
  console, the persona server, openWakeWord, Ollama and llama.cpp (kept as the fallback).
- **One model serves every role.** Keyhole 0.1.27 runs Qwen4-35B-A3B (`UD-Q4_K_M`) with a 65,536-token
  context, and `registry/engines.yaml` maps `chat`, `ha-voice`, `code`, `task` and `deep` to it (decision #98).
  It takes one request at a time and serves one model. It keeps the contexts of up to four other conversations
  in RAM (`KEYHOLE_PARK`, decision #102), which this host sets to four; the repository default is two. Hindsight's
  extraction model and Hermes use the same engine.
- **Versions read from the running containers:** Open WebUI's package reports 0.14.3 (the compose pin was
  first set to 0.13.5 and Dependabot has advanced the digest since), LiteLLM 1.115.1, Hindsight 1.4.1,
  Hermes Agent v1.0.8, and speech to text is whisper.cpp with `large-v3-turbo`.
- **Hermes is the chat front end** (decisions #94 and #97). Its tools come only through the gateway, with its
  own key and a role that limits it to the personal Outline, Tududi, the house, tasks and the person's
  profile (no mail, journal or code memory). Its memory plugin reaches Hindsight through the memory proxy, which
  limits it to two banks (decision #99). Its model reaches the engine through the key proxy.
- **Home Assistant runs on its own host.** It holds the voice pipelines (one per person) and the approvals
  helper and dashboard. It was not re-checked in the 2026-12-29 pass.
- **Identity is real.** Two people plus a household. The gateway ([gateway.md](gateway.md)) gives each person
  only their own tools with their own credentials, holds removals until they confirm, filters tool lists, and
  audits who did what (names of arguments, never values). Pocket ID is the only way into Open WebUI and the
  console; local sign-in is off (decision #68). Keys per app carry a role (decision #89).
- **Approvals reach a phone three ways.** One person's approvals go through ntfy and the other's through
  Supernotify (decisions #72 and #96). An ntfy notification has Approve, Deny and Review buttons; Approve and
  Deny post to a public address that can only decide, and Review opens a page that asks for a Pocket ID sign-in
  and shows the request only to the person it belongs to (decision #101). A removal nobody answers within three
  minutes stays open for 24 hours and runs on a later yes only if the item has not changed (decision #100).
- **Ingest waits for the engine to be quiet** before passive work, by asking the key proxy's activity port
  (decision #98).
- **Open WebUI is declared, not clicked.** `registry/openwebui.yaml` defines the gateway connections and the
  presets, and `novak up` re-applies it (decisions #66, #67).
- **Secrets live in `secrets.env`** (mode 600), not `.env`, which is safe to print (decision #69).
- `novak gateway check` reports two people and twelve entries on Spire.

## Built since the last version

| Decision | What |
|---|---|
| #74, #78 | Tasks as a snapshot; a person's standing instructions as a gateway tool |
| #75, #76 | Code sessions get their own memory bank; code runs offline by default |
| #77, #87 | House tools call Home Assistant directly, and cover thermostats, fans, media and scenes |
| #79 | Konzol lives in this repository and becomes the configuration plane |
| #80, #81 | Backups take one consistent copy; resident models load at start and speed is measured |
| #82, #93, #95 | Mail: read-only, then drafts, then organizing and attachments, with a yes for what leaves the inbox |
| #83, #84, #88 | The live preset file follows the repository; Open WebUI 0.13.5 with image updates as pull requests; tool connections in its environment |
| #85, #86 | A narrow web search; a chat that searched the web cannot use other tools |
| #89, #90 | A key per app with a role; shorter tool definitions |
| #91, #92 | A deep model loaded on demand; a private journal |
| #94, #97 | A host can start part of the stack; the model server and Hermes are part of it |
| #96, #101 | Approvals through ntfy; a decide-only public address and a signed-in review page |
| #98, #102 | Keyhole in place of llama.cpp behind a key proxy; parked conversation contexts |
| #99 | A memory proxy limits an agent to named banks |
| #100 | Queued approvals |

## Verified live, and not

**Checked directly on the running system on 2026-12-29:** the container list and the versions above; the
engine's model, context and parking setting; a removal held, left unanswered past three minutes, then approved
from the phone, which ran it once and sent a "Done" notice; the same removal skipped because the item had changed
after it was asked for; the review page asking for a Pocket ID sign-in and opening afterwards; the three
buttons on an ntfy notification; Hermes' model key working through the key proxy; the memory proxy answering
the two permitted banks and refusing another bank, the list of banks and a wrong key; and a second message to
Hermes starting much faster than the first with parking on.

**Not yet checked live:** Hermes' memory plugin saving through the proxy (retrieval was seen working); the
other person's approvals on ntfy (not switched yet); a person other than the owner trying to open someone's
review page (covered by tests); a power-cut or reboot on the current stack; Home Assistant voice against the
new engine; and everything under Open VERIFY below.

## Decided, not built

- **Persona push to clients** (decision #18's original proposal). Superseded by the router
  existing at all (decision #23); not going to be built.
- **Hosted-provider keys through the router**, so Open WebUI and Pi reach a hosted model with the
  router key and the provider key stays in `secrets.env` (decision #73).
- **A fallback notice when Home Assistant is down**, for people whose approvals still go through it. An
  approval request cannot reach a phone while Home Assistant is unreachable (it expired silently during an
  outage). Approvals through ntfy do not depend on it.
- **A status tool for callers**, so an assistant can answer "did that delete happen?" after a queued approval.
- **Mail changes in the approval queue.** Queued approvals cover notes and tasks only; mail and house
  actions are never queued (decision #100).
- **A way to see and approve configuration edits made in a client's own UI**, written back to the registry.

## Open VERIFY items

Re-checked on 2026-12-29 against the running host where a check was cheap. Each item says **still open**,
**verified** or **overtaken**; items marked still open were not checked and are older than that date.

- **Still open.** **A tap on an approval notification opening the approvals page on iOS.** (For ntfy approvals a tap now opens the ntfy app and the review page is a button, decision #101; this item concerns Supernotify.) The gateway now sends
  the page address as both `clickAction` and `url`, because iOS ignores `clickAction` and was
  opening the app's last page. It needs `approval_page` set in `gateway.yaml` and a real tap on an
  iPhone to confirm. The phone must also reach the console's address, so a roaming phone needs
  Tailscale connected.
- **Still open.** **Supernotify's behaviour across a release.** The gateway's call shape was checked against v2.16.0
  (top-level `actions`, `delivery` and `dry_run`; list-shaped delivery targets; one delivery named
  explicitly). A release could change it; the tests pin what the gateway sends, not what
  Supernotify accepts.
- **Overtaken.** **The Home preset's base model.** Every role now runs the one Qwen4-35B-A3B model (decision #98), so there is no 4B-or-14B choice to test.

- **Still open.** Whether Hindsight has a trash, before trusting `delete` to be
  recoverable.
- ~~Licences marked VERIFY in credits.md~~ Done (decision #47). All
  eight checked directly; none remain. Worth noting: Open WebUI's actual
  licence has a branding-retention clause (exempt under 50 users/30
  days, which this deployment is), and the microWakeWord trainer
  (decision #43) has no LICENSE file at all. That is fine for the local,
  never-redistributed use it gets here, not fine to build on for
  anything redistributed later.
- **Still open.** **The portal's OAuth-group restriction against a live Pocket ID
  login**, on whichever deployment actually runs the portal. Everything
  about TinyAuth's startup and the OIDC connection was verified
  directly; whether `TINYAUTH_APPS_PORTAL_OAUTH_GROUPS` actually refuses
  an account outside `admins.novak` needs a real round trip.
- **Partly verified.** **The exact Pocket ID claim shape** feeding `OWUI_OIDC_ROLES_CLAIM` /
  `OWUI_OIDC_GROUP_CLAIM`. Decode a real ID token after first login. Sign-in to Open WebUI works on Spire with `groups` as the claim and `admins.novak` as the admin group; the decoded token itself was not inspected.
- **Verified in part.** **The `PERSONA_DRIFT` log line (decision #44).** On 2026-12-29 `novak drift --live` ran on Spire and found no warnings in the router logs of the last 24 hours, so the grep works. Not yet confirmed: that the warning appears when Builtin Tools or Memory are switched on for a model preset. **The original text follows.** Its logic was checked offline with `litellm` stubbed
  out. It fires for `chat`/`deep` and stays silent for
  `ha-voice`, but `novak drift --live`'s actual `docker compose logs`
  grep has never been run against a real deployment. Run it on Spire, and
  ideally confirm the warning genuinely appears if Builtin Tools/Memory
  get flipped back on for a model preset.
- **Verified.** **The digest pins (decision #45)** are what Spire runs: every container was pulled and started from a digest. The persona fix was not re-confirmed against the current Open WebUI build (0.14.3). **The original text follows.**
  Confirmed against each registry's manifest API and `docker compose
  config`, not against an actual pull/start. Run `novak update` or a
  fresh `novak up` and confirm all five services still come up; for
  `open-webui` specifically, re-confirm decision #38's persona fix still
  holds against the pinned build through the real chat UI.
- **Still open.** **Wake word deployment to a satellite is not done.** Training itself
  is (decision #43), and the artifact is committed to this repo (decision
  #50), not just local to whichever Mac trained it. What's left is
  device-specific: flashing it onto an actual Voice PE or streaming
  satellite, which `wakeword.md` already flags as costing more than a
  file copy. `openwakeword`'s own server-side model (a different format,
  for Wyoming satellites, see wakeword.md) is a separate, still-untouched
  question.
- **Still open.** **HA's native `litellm` conversation agent is recent.** It worked
  and was verified in testing, but hasn't had the kind of
  real-world daily use that would turn "verified once" into "trusted."
  Worth revisiting after it's actually been lived with for a while.
- **Still open, and a finding.** **HA persona pull (decision #53).** `novak drift --live` on 2026-12-29 reported that `sensor.novak_voice_persona` does not exist on Home Assistant, so the pull from [home-assistant.md](home-assistant.md) is not set up there. **The original text follows.** The
  server and the pull-health check are tested offline and against the
  reference deployment's HA for reachability. Confirm that the Instructions
  template renders the sensor's text (ask `ha-voice` who it is), and that
  `novak drift --live` reports "matches" once the sensor exists.

## Not started

- The rest of Konzol (`console/`, merged into this repository, decision #79). Today, Approvals,
  Memory and Profiles are built, with a gateway status endpoint and a write path that asks for a
  phone confirmation (the first change it can ask for is forgetting a memory). Still to build, in
  this order: Extensions (Toolchest), People, Health, Logs and audit.
- A tagged release: `CHANGELOG.md` exists and is kept under Unreleased, but no release has been cut.
- The old claims about an interactive wizard, `docs/security.md`, `LICENSE`, `CLAUDE.md` and
  version pinning are all done (decisions #45 to #49); see git history for the detail.

## Traps already hit, all documented (still true, still worth knowing)

These are lessons rather than live state. They were not re-tested on 2026-12-29 and are kept as written; any that
names a file or variable was last checked when it was written.

- Login Items, Keychain items, Docker, and Tailscale are **all
  per-account** on macOS. Something set up as the admin user does
  nothing for `novak`. (macOS/oMLX-development-specific; not relevant
  to Spire, which is Linux.)
- `HOST_NAME` does not affect what anything binds to; it only builds
  URLs.
- A dangling symlink or LaunchAgent pointing at an old checkout path
  fails silently, not loudly, and containers with
  `restart: unless-stopped` will keep looking healthy the whole time.
- `up.sh`'s own `envval()` was silently missing a guard that let ANY
  variable newly added to a gating array in `vars.sh` crash the whole
  script under `set -e`, before reaching Docker at all, if that variable
  wasn't yet a line in an already-deployed `.env`. Fixed; worth
  remembering that adding to `REQUIRED_EDITS`/`CONSOLE_EDITS`/`PORTAL_EDITS`
  and similar is not as side-effect-free as it looks without this guard.
- `TINYAUTH_APPURL` (and by extension anything relying on a forward-auth
  cookie domain) must be a real hostname with a scheme. A bare Tailscale
  IP is refused outright.
- A relative bind mount in `docker-compose.yml` resolves against
  `--project-directory`, which `up.sh` and `scripts/novak` both set to
  `$NOVAK_HOME`, not the checkout. When the source doesn't exist there,
  Docker silently creates an empty directory rather than erroring, so
  the failure surfaces later as an `IsADirectoryError` inside whatever's
  reading the file, not as a compose error. `REPO_DIR` is exported by
  both scripts specifically so mounts of repo files can use
  `${REPO_DIR}/...` instead.
- **`reconciler/router_apply.py` silently falls back to the repo's own
  checked-in template `registry/engines.yaml`** if `$NOVAK_HOME` isn't
  set in the shell running it, for example an ad-hoc `root` SSH session,
  rather than however the `novak` CLI normally runs. No error, just the
  wrong file, visible only in the dry-run output naming the wrong
  engine. Pass `NOVAK_HOME=...` explicitly outside the CLI's own
  invocation context (decision #42).
- **Docker container env vars are fixed at container creation.**
  `novak restart <service>` alone does not re-read a changed `env_file`
  A genuinely new variable needs the container recreated
  (`docker compose up -d <service>`, not just a restart), same lesson as
  the `reconciler` one above, hit while debugging tonight (decision #42).
- **A simulation is only a simulation if the flag is where the service looks for it.** A Supernotify
  call with `dry_run` inside `advanced` was not recognised and sent a real notification to two
  phones; `dry_run` belongs at the top level of the call (decision #72).
- **Left to choose, Supernotify sends twice**: through the phone's push delivery and again through
  the person's notify entity. Name the delivery and set `delivery_selection: explicit`.
- **A model silently loses the start of its prompt when it is longer than the window.** Ollama
  truncates; the router and Open WebUI show nothing wrong, and the model "ignores" its
  instructions. Measure tool definitions in tokens before offering them (decision #71).
- **Open WebUI forgets runtime-set tool connections on restart** while `OWUI_PERSISTENT_CONFIG=false`;
  model presets live in its database and survive (decision #66).
- **Piping `novak up` or `novak update` into `head` can stop it before the containers are
  recreated.** Closing the pipe sends SIGPIPE mid-run; let it finish, or send output to a file.
- **A bare `on` or `off` in YAML is a boolean.** A rule listing `[on, off, toggle]` silently became
  `[True, False, "toggle"]`; quote them.
- **Open WebUI's own `ask_user` tool will be used by a small model in place of acting.** Turn
  built-in tools off per preset (`capabilities.builtin_tools: false`).
- **Pi's `edit` tool needs old text that matches in exactly one place**, and a small model will
  repeat an ambiguous edit about a hundred times unless told to use `sed` (decision #73).
- **A retired phone can re-register itself.** Disabling a Mobile App entry in Home Assistant was
  undone once; sign the app out on the phone, then delete the device.
