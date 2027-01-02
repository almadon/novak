# The bespoke components

Most of Novak is upstream software that is configured, not written (Open WebUI, Hindsight, LiteLLM, Outline, Whisper and
others). This page covers what **this repository wrote**: what each piece is for, what it reads and writes, how it fails,
and where its code and tests are. To add to any of them, see [extending.md](extending.md). For why they exist,
[decisions.md](decisions.md); for how they fit together, [architecture.md](architecture.md).

| Component | Where | Runs as | One line |
|---|---|---|---|
| [Gateway](#gateway) | `gateway/` | container `novak-gateway` | One MCP endpoint that knows who is asking, what they may reach and what needs their yes |
| [Console (Konzol)](#console-konzol) | `console/` | container `novak-console` | Web UI over the gateway and memory; asks for changes, holds no power |
| [The `novak` CLI and the reconciler](#the-novak-cli-and-the-reconciler) | `scripts/`, `reconciler/` | on the host | Applies registry files to the running stack |
| [Host helper](#host-helper-and-the-outbox) | `reconciler/host_actions.py` | host process | Does the console's approved requests, from a fixed list |
| [Status reports](#status-reports) | `reconciler/clients_report.py`, `overview_report.py` | host scripts | What the clients have installed; whether containers are up |
| [Ingest](#ingest) | `ingest/` | container `novak-ingest` | Recordings in, notes, memories and proposed tasks out |
| [Key proxies](#key-proxies) | `keyproxy/`, `memproxy/` | containers | A key check in front of the engine; a bank limit in front of memory |
| [Router hooks and persona](#router-hook-and-persona-server) | `router/`, `persona/`, `prompts/` | in the router; container | The persona injected into every request, and served to Home Assistant |
| [Portal](#portal) | `portal/` | Caddy | One static page gating Open WebUI and the console |

## How the pieces talk

```
people and apps ──> Open WebUI, Hermes, coding tools, Home Assistant
                          │ model calls                      │ tool calls
                          ▼                                  ▼
                       router ──> engine             GATEWAY ──> entries (Outline, Tududi, Hindsight, ...)
                                                        ▲  │             and its own built-ins (house, tasks, web, mail)
                       console ── read key / change key ┘  └─ approvals ──> a person's phone
                          ▲
 registry/*.yaml ──> reconciler ──> docker compose        host helper <── outbox <── gateway (after a yes)
```

Three rules hold across all of them:

1. **The gateway is the only place tools are decided.** Identity, per-person credentials, the filter on offered tools,
   the audit and the hold for removals all happen there, so a client cannot have a tool the gateway would have refused.
2. **Nothing that faces a person holds power.** The console and the gateway have no Docker socket. A change goes
   console, then gateway, then a yes on the person's phone, then a file the host helper checks again.
3. **Registry files are the interface.** Components read declarative files in `$NOVAK_HOME/registry/`; `novak drift` shows
   where a deployment differs from the repo.

## Gateway

`gateway/novak_gateway/`, Python standard library plus PyYAML, PyJWT and cryptography. Port 13410 on the host
(container 8000). State is two SQLite files in its data volume: `audit.db` (every call: who, via which client, which
entry and tool, kind, decision, outcome, argument names but never values) and `approvals.db` (held requests).

**What a request goes through** (`service.py`, `server.py`):

1. `auth.py` identifies the caller from the bearer key: a person's own key, an issued key with a role (`keyuse.py`,
   `roles.py`), a trusted client such as Open WebUI that vouches for a signed-in user (`X-Novak-User`, or an OIDC token),
   or the household key (voice satellites).
2. `directory.py` loads `people.yaml`, `gateway.yaml` and `mcp-servers.yaml` and rereads them when they change. A
   problem in one entry is left out and reported (`dir.problems`), not fatal.
3. `list_tools` builds what this caller may see: their entries (`entries_for`), narrowed by the connection's scope
   headers (`X-Novak-Scope`, `X-Novak-Tools`), the key's role, and `tool_filters`; plus the built-ins they may have.
4. `call_tool` re-checks all of that by name, classifies the call (`policy.py`: read, append, modify or destructive from
   the tool's name, or `tool_overrides`), and if the kind is held, sends the person a notice (`notify.py`) and waits
   (`approvals.py`). No answer within the timeout is a no. The result is audited.
5. After a web search, `guard.py` locks reads and changes for 30 minutes on that conversation unless a role says
   `after_search: approve` (decisions #86, #103), because a page can contain instructions.

**Built-in tools** are modules that use the gateway's own knowledge: `house.py` (lean Home Assistant state and device
control), `tasks.py` (a compact Tududi snapshot), `profile.py` (a person's standing instructions), `mail.py`, `web.py`
(Brave search), `slim.py` (shortening large results), `devices.py`.

**Admin endpoints** (the console's, each with its own key and nothing else): `GET /admin/today`, `/admin/clients`,
`/admin/tools`, `/admin/access`, `/admin/overview`, `/admin/actions` (read key, `admin.key_sha256`) and
`POST /admin/changes` (change key, `admin.change_key_sha256`; each change waits for the person's yes). `changes.py` holds
the change framework (`forget_memory`, and the host actions of `hostactions.py`). No admin endpoint sends an address, a
credential or what a person said.

**Fails safe:** an unreadable `keys.yaml` refuses every issued key; an unknown tool or entry is refused; a held change with
no answer is not done; a service that is down is named in the tool list instead of silently missing.

**Tests:** `cd gateway && uv run -q --with pyyaml --with pyjwt --with cryptography python -W ignore -m unittest discover -s tests`.
**Extend:** [a tool](extending.md#add-a-tool), [a built-in tool](extending.md#add-a-built-in-gateway-tool-code),
[a key or role](extending.md#add-a-key-or-a-role), [an approval channel](extending.md#add-an-approval-channel).
Full behaviour: [gateway.md](gateway.md).

## Console (Konzol)

`console/`, a Next.js app (App Router, server components and server actions) signed in through Pocket ID with Auth.js.
Port 13401. See also [console/README.md](../console/README.md).

- **Pages:** Today, Approvals, Memory, Profiles, Appearance for everyone; Overview, Tools, Catalog, Access and Clients for admins
  (members of the admin group, checked again with Pocket ID on every change).
- **Tools** groups entries by the server they are an account on (service, friendly name, organisation), so two servers of
  one service read as two. **Overview** also shows how full each disk is that holds Novak's folders (sizes and the
  mount's name only, written by the host helper every minute), flagged from 90%. It also names the inference engine and the model it was started with (the setting, not an answer from
  the engine).
- **Tools** can also turn an entry off (only one nobody has) or back on, as a host action held for a yes on the phone.
- **Catalog** adds a person's Tududi or Outline account or a Hindsight memory bank (the host action `add_entry`, held for
  a yes on the phone). It never takes a credential: the result says which one to set on the host.
- **Reads** go to the gateway's `/admin/*` paths with the read key, or to Hindsight for memories. Each answer is
  **parsed field by field into known shapes** in `src/lib/*.ts`, so a surprise from the other side cannot reach a page.
- **Writes** are only requests. `src/lib/actions.ts` posts to the gateway's `/admin/changes` with the change key; the
  gateway holds it for the signed-in person's phone yes. The console never decides an approval, calls a tool for
  someone, or touches Docker.
- **One writable place:** `registry/profiles/`, for people's standing instructions. The rest of the registry is mounted
  read-only.
- **Shipped as an image** pinned by digest in `docker-compose.yml`; a change to `console/` needs the pin bumped
  ([extending.md](extending.md#add-a-console-page)).

**Fails safe:** without its keys a page says what is missing; a gateway that does not answer shows a notice, not a
guess. **Tests:** `cd console && npm test && npm run -s typecheck`.

## The `novak` CLI and the reconciler

`scripts/novak` is the command (`novak up`, `update`, `status`, `drift`, `add`, `person`, `key`, `secret`, and more; see
[cli.md](cli.md)). `scripts/up.sh` is what `novak up` runs: it seeds missing config, checks secrets, renders the registry,
starts services, applies settings and warms models.

`reconciler/` holds the appliers, each a small script with no network listener and strict validation, failing closed:

| Script | Applies | Command |
|---|---|---|
| `reconcile.py` | `mcp-servers.yaml` into `docker-compose.mcp.yml` | `novak up`, `novak registry` |
| `router_apply.py` | `engines.yaml` into the router's `config.yaml` | `novak router apply` |
| `omlx_apply.py` | `omlx.yaml` into oMLX's settings | `novak omlx apply` |
| `owui_apply.py` | `openwebui.yaml` into Open WebUI | `novak owui apply` |
| `hermes_apply.py` | `hermes.yaml` into Hermes' config, with backups and rollback | `novak hermes ...` |
| `people.py`, `keys.py`, `instances.py` | the directory, keys and instances | `novak person`, `key`, `add` |
| `registry_sync.py`, `envfile.py` | registry copies and `.env` edits | internal |
| `warm.py`, `bench.py`, `backup.py` | warming, benchmarks, backups | `novak warm`, `bench`, `backup` |

The reconciler is the only part that touches containers, on purpose: an attacker with console access can at most write a
registry file that must still pass validation. **Tests:** `uv run -q --with pyyaml python -m unittest discover -s reconciler/tests`.

## Host helper and the outbox

`reconciler/host_actions.py`, run by `novak actions watch` (started by `novak up` when `KONZOL_ACTIONS=true`; log
`actions.log`, pid `actions.pid` in the Novak folder). It is the console's write path (decision #105).

1. The gateway, after the person says yes, writes `outbox/<id>.json`: `{id, action, params, person, at}`.
2. The helper polls the folder. For each request without a result it **claims** it (an exclusive `.claim` file, so two
   runners cannot both act), **re-validates against its own list** (it trusts nothing in the file), refuses anything older
   than an hour, does it, and writes `<id>.result.json` with `done` or `failed` and a message.
3. The gateway lists requests and results at `/admin/actions`; the Clients page shows them under Requests.

Actions: `client_toolset` (a Hermes toolset on or off on one platform; config copied first, read back, restored if it does
not match), `revoke_key` and `entry_access` (the reconciler's `keys.py` and `people.py`, fixed arguments), `add_entry` (`instances.py add`
with checked answers; the credential is left to the person), `entry_enabled` (`instances.py enable|disable`, then
`novak up`; the registry is put back if that fails), `apply_registry`
(`novak up`), `clients_report` (refresh). It also refreshes the overview report every minute.
**Fails safe:** unknown action, bad parameter, old request or malformed file is `failed`, and nothing runs. After a reboot
it has to be started again, which `novak up` does (VERIFY that `novak up` runs at boot on your host).
**Extend:** [a host action](extending.md#add-a-host-action).

## Status reports

Two host scripts write JSON the gateway passes on to the console, so containers and client internals the gateway cannot see
become visible without giving it access:

- `clients_report.py` (`novak clients report`) writes `status/clients.json`: Hermes toolsets per platform, MCP servers and
  plugins you installed (read with `docker exec ... hermes ...`), and Open WebUI tool servers, tools and functions (its admin
  API). `registry/clients.yaml` can say what is expected; anything else enabled is flagged, never changed.
- `overview_report.py` writes `status/overview.json`: for each container of this project, its name, state, health, uptime
  text and short image name. Nothing else is copied. It also carries drift: setting names and tool entries the repo and the
  host disagree on, and the router's persona warnings in 24 hours (names and a count, never a value).

Both only read. The gateway container mounts `status/` read-only.

## Ingest

`ingest/novak_ingest/`, an optional service (`INGEST_ENABLED=true`). A recording arrives over HTTP or an inbox folder
(`api.py`); the worker (`worker.py`) cuts it at silences (`chunk.py`), transcribes each chunk with whisper.cpp (`stt.py`),
summarises with the `chat` role (`summarize.py`, `llm.py`, with the transcript framed as untrusted), writes a note and sends
it to **sinks** (`sinks.py`), which call the owner's own tools through the gateway. Tasks become proposals the person approves
(`notify.py`). Work starts only when no model has been used for a quiet window (`idle.py`), so chat and voice always win.
Progress is saved after every unit (`store.py`). Behaviour is `registry/ingest.yaml`. Full detail: [ingest.md](ingest.md).
**Tests:** `cd ingest && python3 -m unittest discover -s tests`. **Extend:** [a sink](extending.md#add-an-ingest-sink),
[an engine's idle probe](extending.md#add-an-engine).

## Key proxies

Two small asyncio proxies that exist to hold a key so a client does not have to:

- `keyproxy/proxy.py` (compose service `keyhole`, container `novak-accessproxy`) sits in front of the Keyhole engine, which
  accepts one key. It accepts any key in llama.cpp's `api-keys.txt`, forwards with Keyhole's own key, so removing a line
  revokes a client and no client key reaches the engine. It handles one request per connection both ways (no smuggling),
  streams replies, and exposes a second unpublished port saying whether the model is in use (ingest's probe).
- `memproxy/memproxy.py` (container `novak-memproxy`) sits in front of Hindsight, which has one key that opens every bank. It
  gives a client (Hermes) its own key that reaches only the banks in `MEMPROXY_BANKS` and only the listed calls, and swaps in
  Hindsight's key on the way through.

**Extend:** [a memory bank](extending.md#add-a-memory-bank) (add it to `MEMPROXY_BANKS` if a proxied client needs it).

## Router hook and persona server

`router/persona_hook.py` is a LiteLLM hook that injects the persona from `prompts/` into requests by role (`chat` and `deep` get
`novak-chat.md`, `ha-voice` gets `novak-voice.md`); it rereads the file on every request, so a prompt edit needs no restart. Home Assistant always sends
its own system message, so `persona/server.py` serves the same text over a read-only HTTP route that Home Assistant polls
(decision #53). `prompts/` is therefore the one copy. **Extend:** a new role gets its prompt by being added to the role-to-file map
in the hook (`CLIENT_MANAGED_PERSONA` lists roles whose client supplies its own, which are skipped); a new prompt is a file in `prompts/`.

## Portal

`portal/` is optional (the `portal` compose profile): one static page with a tab per app, served by a Caddy instance that
forward-auths every request against TinyAuth and the `admins.novak` group in Pocket ID. It protects that page only and fronts
nothing else (see [proxy.md](proxy.md)).

## Where state lives

| What | Where |
|---|---|
| Live configuration (yours to edit) | `$NOVAK_HOME/registry/*.yaml`, `prompts/` |
| Secrets | the host's keychain or `secrets.env`; `.env` holds names and non-secret settings |
| Audit and approvals | the gateway's data volume (`audit.db`, `approvals.db`) |
| Memory | the Hindsight volume |
| Host helper traffic | `$NOVAK_HOME/outbox/` (requests, results, claims), `actions.log` |
| Status reports | `$NOVAK_HOME/status/` (`clients.json`, `overview.json`) |
| Backups made by Novak's commands | beside the file, named `.bak-<time>` |
