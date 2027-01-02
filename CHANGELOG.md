# Changelog

What changed in Novak and why. Entry types follow
[conformIT's changelog standard](https://github.com/almadon/conformIT/blob/main/docs/changelog-and-versioning.md).
Add an entry under Unreleased when a change merges.

**Versions.** Novak has cut no releases and has no tags: a host follows `main`. If releases start, they are
to be date versions (`YEAR.MONTH.NUMBER`).

## Unreleased

- **Added**: the Overview page names the inference engine and the model and context it was started with (`engine` in the host report; a setting, not a query of the engine).
- **Fixed**: `novak actions` now passes the helper the settings the Overview report reads (`KEYHOLE_DATA_DIR`, `KEYHOLE_MODELS_DIR`, `HINDSIGHT_DATA_DIR`, `OWUI_DATA_DIR`, `COMPOSE_PROJECT_NAME`, `KEYHOLE_MODEL`, `KEYHOLE_CTX`). Without them the Storage section saw only two folders when the helper made the report.
- **Added**: the Tools page can turn an entry off (only one nobody has) or back on: a host action, `entry_enabled`, held for a yes on the phone. The host edits the entry's `enabled:` line (`instances.py enable|disable`), then runs `novak up`, and puts the registry back if that fails. `/admin/tools` also lists switched-off entries by name (decision #113).
- **Added**: a Catalog page in the console: ask to add a person's Tududi or Outline account or a Hindsight memory bank, held for a yes on the phone and made by the host helper (`add_entry`, decision #112). The credential is never typed there; the result says which variable to set. The old `/admin` placeholder now goes to it.
- **Added**: the console's Tools page groups entries by server (service, friendly name, org), and Overview has a Storage section: used and total per disk that holds Novak's folders, flagged at 90%. The host report gains `storage` (disk name and sizes only); `/admin/tools` gains `service` and `instance`.
- **Added**: an optional organisation for an instance (`org`): `novak instance org tududi 1 acme`, asked once by `novak add`, shown by `novak instances`, `novak secret list`, `/admin/tools` and the console's Tools page (decision #111).
- **Added**: `novak config prune` keeps the newest five timestamped backups of `.env` and `secrets.env` and removes the rest; `novak adopt` runs it after changing `.env`. Backups with a chosen name are left alone.
- **Added**: a friendly name for an instance (`instance_name`): `novak instance name tududi 1 Family tasks`, asked once by `novak add`, shown by `novak instances`, `novak secret list` and the console's Tools page (decision #111).
- **Changed**: `novak drift --adopt` is gone; `novak adopt --no-pull` does the settings-only step, and `novak adopt` also pulls. `drift` now only reports. `docs/cli.md` says which of up, update, adopt and drift to use when.
- **Fixed**: `novak drift` and the Overview page no longer call a setting a leftover when `.env.example` offers it commented out, and `novak config tidy` writes such a setting in its section instead of the end block. `docs/cli.md` now documents `config check` and `config tidy`.
- **Changed**: `novak secret set` and `novak config set` no longer refuse a name this checkout has not listed; they warn and store it, and only refuse a name that is not a valid variable name.
- **Added**: the Overview page shows where the deployment differs from the repo (setting names, tool entries, persona warnings; names only), from the host's overview report (decision #110).
- **Fixed**: the last console pin bump also overwrote Open WebUI's image digest, so `novak update` could not pull it. Open WebUI is back on its own digest and the console is on the build with Overview and Access.
- **Added**: the Access page can revoke an app's key and give or take an entry, each held for a yes on the phone and done by the host helper (`revoke_key`, `entry_access`; decision #109).
- **Changed**: the console image pin moves to the build for commit a8b2dda, which adds the Overview and Access pages.
- **Added**: an Overview page in the console (admins only) and `GET /admin/overview` on the gateway: whether each container is running and healthy, what the gateway left out when loading, and approvals waiting. The host writes the container report (`reconciler/overview_report.py`) at `novak up` and every minute while `novak actions watch` runs.
- **Changed**: the console image pin moves to the build for commit 8dfefd6, which adds the Tools page.
- **Added**: an Access page in the console (admins only) and `GET /admin/access` on the gateway: people, the keys issued for apps (never the keys) and what each role allows. Read-only.
- **Added**: a Tools page in the console (admins only) and `GET /admin/tools` on the gateway: every entry, who has it, which roles reach it, and its use in the last 7 days. Read-only.
- **Changed**: the console image pin moves from the 2026-11-21 build to the one for commit 32e436b, so a host that runs the console gets the Clients page and its switches.
- **Fixed**: the console helper (`novak actions`) cannot be run twice on one request: each is claimed first.
- **Added**: the console's write path. The Clients page has switches for Hermes toolsets, an apply button and a refresh; each change is held for a yes on the phone, written to an outbox and done by a helper on the host (`novak actions`, `KONZOL_ACTIONS=true`), from a fixed list.
- **Added**: a Clients page in the console (admins only) and `novak clients report`, which read what Hermes and Open WebUI have installed and enabled and flag anything `registry/clients.yaml` does not list. Read-only.
- **Added**: a role may set `after_search: approve`, so an agent that sends no chat id can go on after a web search: reads run, changes ask the phone first. The default is unchanged.
- **Changed**: documentation brought in line with the running host: the README, architecture, state notes, engines, CLI reference, docs index and the architecture diagram now cover Keyhole, Hermes, the memory proxy and ntfy approvals; decisions #99 to #102 record the memory proxy, queued approvals, the review page's sign-in and engine parking; example domains and storage paths are placeholders. The compose comment on Open WebUI's pin no longer claims 0.13.5.
- **Added**: `novak hermes` declares and checks Hermes Agent's settings in `registry/hermes.yaml`: `drift` reports differences, `apply` changes only what the file names (copies first, read back, restart, undo on failure) and `rollback` puts a copy back. `novak up` applies it when the file exists.
- **Changed**: the Keyhole engine now parks up to two other conversations' contexts in RAM (`KEYHOLE_PARK`, `KEYHOLE_PARK_GB`), so a long agent conversation is not read again from the start each time another caller's request comes between. Restart the engine to apply.
- **Added**: the approval review page can require a Pocket ID sign-in (`signin:` in `gateway.yaml`), and opens only for the person the request is for.
- **Changed**: an ntfy approval's tap now opens the ntfy app, and the review page is a third button, Review.
- **Added**: queued approvals. With a `queue` block in `gateway.yaml`, a removal nobody answered within three
  minutes stays open for hours and runs on a later yes, if the item is unchanged; the person is told the result.
- **Changed**: a removal whose notification cannot be sent now fails at once instead of waiting out its timeout.
- **Added**: an optional memory proxy gives an agent its own key to the memory engine, limited to the banks
  you name.
- **Changed**: the Keyhole key proxy's container is now `novak-accessproxy`, so it is not mistaken for the model server (`novak-keyhole-engine`). Its service name and network name are unchanged.
- **Added**: `GATEWAY_APPROVAL_URL` lets ntfy's approval buttons work from outside the tailnet, through a
  path that only decides.
- **Added**: Ingest can wait for Keyhole to be quiet (`idle.probe: keyhole`). Without it, ingest on a host
  with no Ollama never processed anything.
- **Added**: Optional `keyhole` engine in place of `llamacpp`, with a key check that accepts llama.cpp's keys.
  See docs/engines.md and decision #98.
- **Added**: `novak config check` and `novak config tidy` for `.env`.
- **Fixed**: `novak update` no longer re-adds secrets to `.env` on Linux, which piled up repeated comments.
- **Added**: `NOVAK_BIND` publishes every client-facing port on one address. Hindsight stays as it was.
- **Added**: `LLAMACPP_NETWORK_ALIAS` keeps an old address for the model server working.
- **Changed**: Containers are named `novak-<service>`, without the `-1` suffix. The next `novak up` recreates them.
- **Added**: Optional `llamacpp` and `hermes` services, so `novak` starts and updates the model server and
  agent too. See docs/hermes-and-llamacpp.md and decision #97.
- **Added**: The router can use a llama.cpp server on another Docker network (`ENGINE_NETWORK`,
  `LLAMACPP_BASE_URL`, `LLAMACPP_API_KEY`). See docs/engines.md.
- **Fixed**: An engine in another container on port 8000 is no longer mistaken for oMLX.
- **Added**: Approvals through ntfy, with Approve and Deny buttons and no Home Assistant. See decision #96.
- **Added**: Mail can be marked, moved, snoozed (`mail: {organize: true}`) and attachments read
  (`mail: {attachments: true}`). Anything leaving the inbox waits for approval. Rebuild the gateway image for
  PDF attachments. See decision #95.
- **Added**: `NOVAK_SERVICES` in `.env` starts only the services you name, for a host that uses another agent
  in front of the gateway. Blank keeps today's behaviour; see decision #94.
- **Added**: A `mail_draft` tool, off unless `mail: {draft: true}`, and a `gtd` key role for mail, tasks and
  Tududi. Drafts are never sent. See decision #93.
- **Added**: Hindsight can use a model server outside the stack (`HINDSIGHT_LLM_API_KEY`, `ENGINE_NETWORK`).
- **Fixed**: On Unraid, `novak down` left the gateway and ingest running.
- **Added**: A Journal preset in Open WebUI: a private place to talk, on the local chat model with no internet,
  house, task or mail tools, and a separate Hindsight bank (`journal-alice`) that no other preset can reach.
  A host needs the registry entry, the `people.yaml` line and `novak owui apply`; see decision #92.
- **Changed**: The `deep` model on Spire is now Qwen3.6-35B-A3B (Unsloth 4-bit), about twice as fast as the
  27B it replaces. It loads on demand and evicts chat and voice, so the next chat waits 10 to 20 seconds.
  A host that wants it needs the model pulled and `registry/engines.yaml` edited; see decision #91.
- **Changed**: The gateway offers shorter tool definitions: descriptions cut to their first paragraph, schema
  furniture removed, and Hindsight's `recall` and `retain` show only the parameters a person's chat needs. The
  tools in the Novak preset take about 27% fewer tokens (12.7k to 9.2k characters). Set `slim_tools: false` in
  `gateway.yaml` to turn it off.
- **Docs**: Marked docs/STATE.md as out of date, since it stops at decision #73 and could mislead. ([#183](https://github.com/almadon/novak/pull/183))
- **Docs**: Added this changelog and rebuilt the history so far, so a host owner can see what an update brings
  without reading every pull request. ([#183](https://github.com/almadon/novak/pull/183))

## 2026-08-19 to 2026-12-01, never released (reconstructed from the pull request record)

Written on 2026-12-05 from merged pull requests, not at the time. Related changes are grouped. Nothing here
shipped under a version. The reasoning behind most designs is in [docs/decisions.md](docs/decisions.md).

### Changes that need action on an existing host

- **Changed (breaking)**: The router requires a key, `ROUTER_API_KEY`, which every client of it presents,
  because LiteLLM 1.105 refuses to start without one. ([#94](https://github.com/almadon/novak/pull/94))
- **Changed (breaking)**: Credentials are named service, instance and user (for example
  `TUDUDI_1_BOB_API_TOKEN`), because the old names did not say whether a part was an instance or a person.
  ([#98](https://github.com/almadon/novak/pull/98))
- **Changed (breaking)**: `HA_MCP_TOKEN`, `TUDUDI_API_TOKEN` and the single-account `tududi` entry are gone,
  since nothing used them. ([#101](https://github.com/almadon/novak/pull/101))
- **Changed (breaking)**: Hindsight's API is published on the host's loopback address only; other services
  reach it by its service name, and Home Assistant reaches memory through the gateway. ([#103](https://github.com/almadon/novak/pull/103), [#151](https://github.com/almadon/novak/pull/151))
- **Changed**: Linux secrets moved from `.env` to `secrets.env` (mode 600), so `.env` is safe to print.
  `novak up` moves them itself. ([#115](https://github.com/almadon/novak/pull/115))

### Security

No releases exist, so a checkout from before a change is affected and updating `main` is the fix. No advisory
was published for any of these, and the record does not say any was exploited.

- **Security**: Open WebUI's session key is pinned. Left unset it changed at every restart and signed
  everyone out. ([#46](https://github.com/almadon/novak/pull/46))
- **Security**: Open WebUI admin can be granted through the identity provider's `admins.novak` group, and
  local sign-in can be turned off. ([#34](https://github.com/almadon/novak/pull/34), [#113](https://github.com/almadon/novak/pull/113))
- **Security**: The router and Ollama, then the MCP servers, can be bound to one address instead of every
  interface. ([#68](https://github.com/almadon/novak/pull/68), [#69](https://github.com/almadon/novak/pull/69))
- **Security**: Hindsight's published API is loopback only. ([#103](https://github.com/almadon/novak/pull/103))
- **Security**: Linux secrets live in their own private file. ([#115](https://github.com/almadon/novak/pull/115))
- **Security**: The console moved to Next 16.4.6 after a critical advisory for 16.0.0 to 16.4.4, and its
  build now fails on a high or critical production advisory. ([#133](https://github.com/almadon/novak/pull/133), [#139](https://github.com/almadon/novak/pull/139))
- **Security**: Once a chat holds web search results, the gateway refuses every other tool there, because
  those results are text that strangers wrote. ([#176](https://github.com/almadon/novak/pull/176))
- **Security**: Scripts no longer create world-writable files. A root login with umask 000 had left settings
  and mounted code writable by anyone. ([#178](https://github.com/almadon/novak/pull/178))
- **Security**: Each app can have its own key with a role the gateway enforces. Before, a person's one key
  reached everything and the narrowing headers were chosen by the app. ([#180](https://github.com/almadon/novak/pull/180))

### Added

- **Added**: `novak` command line: secrets made without being shown, `drift`, `adopt`, `update`, an
  interactive menu and live registry checks, so a deployment can be kept in step with the repository without
  hand editing. ([#5](https://github.com/almadon/novak/pull/5), [#7](https://github.com/almadon/novak/pull/7), [#11](https://github.com/almadon/novak/pull/11), [#32](https://github.com/almadon/novak/pull/32), [#38](https://github.com/almadon/novak/pull/38), [#41](https://github.com/almadon/novak/pull/41), [#43](https://github.com/almadon/novak/pull/43))
- **Added**: Open WebUI sign-in through Pocket ID, and a portal page over Open WebUI and the console. ([#10](https://github.com/almadon/novak/pull/10), [#35](https://github.com/almadon/novak/pull/35))
- **Added**: oMLX models and profiles applied from the registry. The reason was a setting table that could be
  applied and re-checked by machine. ([#8](https://github.com/almadon/novak/pull/8))
- **Added**: A model router with per-role settings and `registry/engines.yaml`, so clients ask for a role
  rather than a model. ([#39](https://github.com/almadon/novak/pull/39), [#49](https://github.com/almadon/novak/pull/49), [#71](https://github.com/almadon/novak/pull/71))
- **Added**: Brave Search and Open Terminal registry entries (Open Terminal disabled by default). ([#36](https://github.com/almadon/novak/pull/36), [#45](https://github.com/almadon/novak/pull/45))
- **Added**: Voice: the "Hey Novak" wake word model, a persona Home Assistant fetches from a small server,
  and drift checks for it. ([#56](https://github.com/almadon/novak/pull/56), [#63](https://github.com/almadon/novak/pull/63), [#65](https://github.com/almadon/novak/pull/65), [#67](https://github.com/almadon/novak/pull/67))
- **Added**: Ollama context, flash attention and cache settings, and a warm-up at start with `novak bench`,
  to keep models resident and replies quick. ([#72](https://github.com/almadon/novak/pull/72), [#155](https://github.com/almadon/novak/pull/155))
- **Added**: Ingest, an optional service that turns recordings into notes and tasks, delivering as the
  recording's owner. ([#74](https://github.com/almadon/novak/pull/74), [#81](https://github.com/almadon/novak/pull/81), [#100](https://github.com/almadon/novak/pull/100))
- **Added**: The ingest and gateway images are built in CI, because building them on the host was slow. ([#93](https://github.com/almadon/novak/pull/93))
- **Added**: `novak add`, for more than one instance of an integration, and `url_env` for addresses that are
  secrets. ([#80](https://github.com/almadon/novak/pull/80), [#96](https://github.com/almadon/novak/pull/96))
- **Added**: The gateway, one tool endpoint that knows who is asking, with people, per-person credentials and
  approval before removals, because each client held identity differently. ([#85](https://github.com/almadon/novak/pull/85))
- **Added**: Approvals with buttons on the phone, an approvals page and delivery through Supernotify.
  ([#105](https://github.com/almadon/novak/pull/105), [#108](https://github.com/almadon/novak/pull/108), [#120](https://github.com/almadon/novak/pull/120))
- **Added**: Short house, tasks and profile tools, per-connection narrowing and a tool allowlist, because the
  full tool lists were far larger than the models' context. ([#89](https://github.com/almadon/novak/pull/89), [#111](https://github.com/almadon/novak/pull/111), [#119](https://github.com/almadon/novak/pull/119), [#124](https://github.com/almadon/novak/pull/124), [#128](https://github.com/almadon/novak/pull/128), [#132](https://github.com/almadon/novak/pull/132))
- **Added**: Open WebUI tool connections and presets declared in a file, including Home, an offline Code
  preset with its own memory, and model capabilities. ([#109](https://github.com/almadon/novak/pull/109), [#112](https://github.com/almadon/novak/pull/112), [#118](https://github.com/almadon/novak/pull/118), [#125](https://github.com/almadon/novak/pull/125), [#126](https://github.com/almadon/novak/pull/126))
- **Added**: Pi configuration for the router, with editing rules for local models. ([#122](https://github.com/almadon/novak/pull/122))
- **Added**: Plain notices through Apprise, with one retry by email. ([#116](https://github.com/almadon/novak/pull/116), [#131](https://github.com/almadon/novak/pull/131))
- **Added**: The console joined this repository and gained Profiles, Today, Memory, Approvals, themes and
  appearance. Forgetting a memory needs a yes on the person's phone. ([#133](https://github.com/almadon/novak/pull/133), [#138](https://github.com/almadon/novak/pull/138), [#142](https://github.com/almadon/novak/pull/142), [#144](https://github.com/almadon/novak/pull/144), [#146](https://github.com/almadon/novak/pull/146), [#162](https://github.com/almadon/novak/pull/162))
- **Added**: `novak backup`, one consistent copy of settings, secrets, registry and databases. ([#152](https://github.com/almadon/novak/pull/152))
- **Added**: Read-only mail through MailFlow, usable only on a connection that names it, since mail is text
  anyone can send. ([#161](https://github.com/almadon/novak/pull/161))
- **Added**: Web search for listed people, and a notice when a connected service is down, after a task server
  failed silently. ([#175](https://github.com/almadon/novak/pull/175))
- **Added**: Thermostat, fan, media and scene tools with limits held by the gateway. ([#177](https://github.com/almadon/novak/pull/177))

### Changed

- **Changed**: Spire became the main host in place of the Mac, and Novak became multi-platform. ([#48](https://github.com/almadon/novak/pull/48), [#49](https://github.com/almadon/novak/pull/49), [#54](https://github.com/almadon/novak/pull/54))
- **Changed**: Whisper and Piper moved to Home Assistant's own add-ons, and the recommended conversation agent
  became its built-in LiteLLM integration. ([#50](https://github.com/almadon/novak/pull/50), [#53](https://github.com/almadon/novak/pull/53))
- **Changed**: Images are pinned by digest rather than a moving tag. ([#57](https://github.com/almadon/novak/pull/57))
- **Changed**: `novak up` output is in sections, and `novak update` adopts new settings first and recreates
  services whose mounted code changed. ([#90](https://github.com/almadon/novak/pull/90), [#91](https://github.com/almadon/novak/pull/91))
- **Changed**: Device calls that are harmless run without approval; locks, alarms, covers and climate are
  held. ([#97](https://github.com/almadon/novak/pull/97), [#104](https://github.com/almadon/novak/pull/104))
- **Changed**: Ingest adds tasks at once and confirms only removals. ([#86](https://github.com/almadon/novak/pull/86))
- **Changed**: The voice persona is told to act rather than announce, and to name entities in house calls.
  ([#70](https://github.com/almadon/novak/pull/70), [#114](https://github.com/almadon/novak/pull/114), [#127](https://github.com/almadon/novak/pull/127))
- **Changed**: Secrets are listed alphabetically. ([#110](https://github.com/almadon/novak/pull/110))

### Removed

- **Removed**: The `ha-mcp` route for house tools, replaced by direct calls to Home Assistant. ([#130](https://github.com/almadon/novak/pull/130))
- **Removed**: A duplicate wake word manifest. ([#64](https://github.com/almadon/novak/pull/64))

### Fixed

- **Fixed**: An unconfigured integration, or an `EDIT-ME` address, no longer blocks the stack or passes as
  configured. ([#1](https://github.com/almadon/novak/pull/1), [#42](https://github.com/almadon/novak/pull/42))
- **Fixed**: Install paths for the LaunchAgent and the command line link. ([#28](https://github.com/almadon/novak/pull/28), [#31](https://github.com/almadon/novak/pull/31))
- **Fixed**: Open WebUI's background calls skip the persona, which had made replies lag. ([#44](https://github.com/almadon/novak/pull/44))
- **Fixed**: `.env` is authoritative over Open WebUI's database, and its sign-in callback is pinned. ([#12](https://github.com/almadon/novak/pull/12), [#13](https://github.com/almadon/novak/pull/13))
- **Fixed**: Home Assistant could not authenticate to Hindsight; a header-adding proxy was introduced then.
  ([#16](https://github.com/almadon/novak/pull/16))
- **Fixed**: `novak drift` reads `HA_URL` correctly and reports check failures; the commit hook rejects
  capitalised and gerund subjects. ([#30](https://github.com/almadon/novak/pull/30), [#66](https://github.com/almadon/novak/pull/66))
- **Fixed**: Ingest's Whisper command, dates in summaries and push through Ticker. ([#75](https://github.com/almadon/novak/pull/75), [#76](https://github.com/almadon/novak/pull/76), [#77](https://github.com/almadon/novak/pull/77), [#78](https://github.com/almadon/novak/pull/78), [#79](https://github.com/almadon/novak/pull/79))
- **Fixed**: `novak secret list`, new instance variables, `NOVAK_HOME` for helpers, and reusing an existing
  memory bank when adding a person. ([#82](https://github.com/almadon/novak/pull/82), [#87](https://github.com/almadon/novak/pull/87), [#99](https://github.com/almadon/novak/pull/99))
- **Fixed**: Approval notices: no unreachable link, one notice instead of two, and a tap that opens the page.
  ([#107](https://github.com/almadon/novak/pull/107), [#121](https://github.com/almadon/novak/pull/121), [#148](https://github.com/almadon/novak/pull/148))
- **Fixed**: The house tools read the address from `GATEWAY_HA_URL`. ([#129](https://github.com/almadon/novak/pull/129))
- **Fixed**: Preset changes in the repository reach the host, and both everyday models stay loaded. ([#166](https://github.com/almadon/novak/pull/166))
- **Fixed**: Open WebUI lost its tool connections on restart. First re-applied by `novak up`, later given to
  it at start so a reboot keeps them. ([#117](https://github.com/almadon/novak/pull/117), [#179](https://github.com/almadon/novak/pull/179))

### Dependencies

None of these was recorded as a security fix, except the console's Next update listed under Security. A
short code is the start of an image digest.

- **Changed**: Open WebUI 0.11.4 to 0.12.0, to 0.12.3 (adding an API keys switch), to 0.13.5, then digest
  `e0dc5a8` to `ff7f7cb`. ([#88](https://github.com/almadon/novak/pull/88), [#95](https://github.com/almadon/novak/pull/95), [#168](https://github.com/almadon/novak/pull/168), [#173](https://github.com/almadon/novak/pull/173))
- **Changed**: Hindsight to 0.10.3, then digest `b5da1a9` to `469ca4b`. ([#92](https://github.com/almadon/novak/pull/92), [#169](https://github.com/almadon/novak/pull/169))
- **Changed**: Ollama to 0.40.3, then 0.40.3 to 0.40.19. ([#92](https://github.com/almadon/novak/pull/92), [#167](https://github.com/almadon/novak/pull/167))
- **Changed**: LiteLLM to 1.106.0, then digest `2e4c037` to `83ead05`. ([#101](https://github.com/almadon/novak/pull/101), [#170](https://github.com/almadon/novak/pull/170))
- **Changed**: Python image digest `2d9aefe` to `e4bc83a`. ([#174](https://github.com/almadon/novak/pull/174))
- **Changed**: Console: Node 22-alpine to 26-alpine; react and react-dom to 19.3.1; `@types/react` 19.3.0 to
  19.3.3; `@types/node` 26.6.5 to 26.6.6, to 26.6.10, to 26.6.11. ([#134](https://github.com/almadon/novak/pull/134), [#135](https://github.com/almadon/novak/pull/135), [#140](https://github.com/almadon/novak/pull/140), [#164](https://github.com/almadon/novak/pull/164), [#165](https://github.com/almadon/novak/pull/165), [#171](https://github.com/almadon/novak/pull/171))
- **Changed**: Console image pins moved to each build, the last one digest `4a72528` to `6dfcaf6`.
  ([#139](https://github.com/almadon/novak/pull/139), [#141](https://github.com/almadon/novak/pull/141), [#143](https://github.com/almadon/novak/pull/143), [#145](https://github.com/almadon/novak/pull/145), [#147](https://github.com/almadon/novak/pull/147), [#163](https://github.com/almadon/novak/pull/163), [#172](https://github.com/almadon/novak/pull/172))

### Docs

- **Docs**: Setup, proxy, identity, wake word and Home Assistant pages written and corrected against the live
  deployment. ([#2](https://github.com/almadon/novak/pull/2), [#3](https://github.com/almadon/novak/pull/3), [#6](https://github.com/almadon/novak/pull/6), [#9](https://github.com/almadon/novak/pull/9), [#14](https://github.com/almadon/novak/pull/14), [#17](https://github.com/almadon/novak/pull/17), [#18](https://github.com/almadon/novak/pull/18), [#27](https://github.com/almadon/novak/pull/27), [#40](https://github.com/almadon/novak/pull/40), [#51](https://github.com/almadon/novak/pull/51), [#52](https://github.com/almadon/novak/pull/52), [#54](https://github.com/almadon/novak/pull/54), [#55](https://github.com/almadon/novak/pull/55), [#83](https://github.com/almadon/novak/pull/83), [#84](https://github.com/almadon/novak/pull/84), [#100](https://github.com/almadon/novak/pull/100), [#102](https://github.com/almadon/novak/pull/102))
- **Docs**: Decisions recorded for the routing layer, provisioning, agent capabilities and model memory.
  ([#4](https://github.com/almadon/novak/pull/4), [#19](https://github.com/almadon/novak/pull/19), [#33](https://github.com/almadon/novak/pull/33), [#73](https://github.com/almadon/novak/pull/73))
- **Docs**: Audited against conformIT; added licence, `CLAUDE.md`, checked third-party licences, rewrote
  security, architecture and state, and did a tone pass. ([#29](https://github.com/almadon/novak/pull/29), [#37](https://github.com/almadon/novak/pull/37), [#58](https://github.com/almadon/novak/pull/58), [#59](https://github.com/almadon/novak/pull/59), [#60](https://github.com/almadon/novak/pull/60), [#61](https://github.com/almadon/novak/pull/61), [#62](https://github.com/almadon/novak/pull/62), [#123](https://github.com/almadon/novak/pull/123), [#149](https://github.com/almadon/novak/pull/149), [#150](https://github.com/almadon/novak/pull/150),
  [#153](https://github.com/almadon/novak/pull/153), [#154](https://github.com/almadon/novak/pull/154), [#156](https://github.com/almadon/novak/pull/156), [#157](https://github.com/almadon/novak/pull/157), [#158](https://github.com/almadon/novak/pull/158))
- **Docs**: Added issue templates and ignored local chat exports. ([#20](https://github.com/almadon/novak/pull/20), [#47](https://github.com/almadon/novak/pull/47))
