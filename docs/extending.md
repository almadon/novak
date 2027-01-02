# Extending Novak: recipes

How to add the things you will actually want to add: a tool, a model, a memory bank, a person, a key. Each recipe
says which files change, which command applies it, and how to check it worked. For what each component is and how it
works inside, read [components.md](components.md) first; for why it is built this way, [decisions.md](decisions.md).

Two rules hold for every recipe:

- **Live configuration lives on the host, in `$NOVAK_HOME/registry/`.** The copies in this repo's `registry/` are
  starting templates, copied once by `novak up`. Edit the deployed copy; keep a backup first (the `novak` commands
  below do that for you). `novak drift` shows where the two differ.
- **Secrets never go in a registry file.** A file names a variable (`auth: TUDUDI_1_BOB_API_TOKEN`); the value is set
  with `novak secret set NAME`, which prompts without echoing. The examples use `alice`, `bob` and `example.com`.

Contents: [a tool](#add-a-tool) · [a built-in gateway tool](#add-a-built-in-gateway-tool-code) · [a model or role](#add-a-model-or-a-role)
· [an engine](#add-an-engine) · [a memory bank](#add-a-memory-bank) · [a person](#add-a-person) · [a key or a role](#add-a-key-or-a-role)
· [what a client may have](#declare-what-a-client-may-have) · [an approval channel](#add-an-approval-channel)
· [an ingest sink](#add-an-ingest-sink) · [a console page](#add-a-console-page) · [a host action](#add-a-host-action)

## Add a tool

A tool reaches a model through the gateway as an **entry** in `registry/mcp-servers.yaml`. There are two kinds.

| Kind | When | What Novak does |
|---|---|---|
| `external` | The service already speaks MCP somewhere (Outline, Tududi, a hosted server). | Nothing is started. The entry records where it is and which variable holds its credential. |
| `container` | An MCP server you want Novak to run. | `novak up` renders the entry into `docker-compose.mcp.yml` and starts it. |

**The usual way: `novak add`.** It writes the entry, validates the result and puts the old file back if it does not
load, then prompts for the new secret.

```bash
novak add outline alice          # alice's account on an Outline wiki
novak add mcp                    # any other MCP server, by URL
novak add vikunja household      # another container
```

Then:

1. `novak registry --check` makes a real call per endpoint with its key. 200 means it authenticates, 401 means the
   key is wrong.
2. `novak up` applies it.
3. **Give it to someone.** An entry nobody has is offered to nobody. For a personal account the entry is added to
   that person's `entries` in `people.yaml` (`novak person attach alice outline-1-alice`, see [gateway.md](gateway.md));
   for a shared one, `novak person share`. An entry listed for one person must not be listed for another, because it
   holds one credential, which stands for one person (the gateway refuses it).
4. **Trim what it offers.** A service with 70 tools costs a small model its context and its judgement. In
   `gateway.yaml`, `gateway.tool_filters` matches an entry name by glob and lists the tools to `allow` (and `deny`):

   ```yaml
   gateway:
     tool_filters:
       - entries: "outline-*"
         allow: [list_documents, fetch, create_document, update_document, delete_document]
   ```

   A filtered tool is not listed and cannot be called by name. Start with a short list and add what people ask for.
5. **Say which tools are dangerous.** The gateway judges a tool read, append, modify or destructive from its name. Where
   the name misleads, override it under `gateway.tool_overrides`, keyed by entry name:

   ```yaml
   gateway:
     tool_overrides:
       outline-1-alice: {purge_trash: destructive}
   ```

   Destructive tools wait for the person's yes on their phone. A role (below) also reads these kinds.
6. `novak gateway check` says whether the settings make sense. Then check from the **Tools page** of the console: the
   entry should show who has it and which roles reach it. Make one call from a client and look at the audit
   (`novak gateway audit alice`).

Writing the entry by hand is the same as `novak add` without the checks: the schema is documented at the top of
`registry/mcp-servers.yaml`. A risk level above `standard` has to be accepted with a reason; that record is the point.

**Name an instance.** `tududi-1-alice` tells a program which server, but not a person. Give the server a friendly
name once and it is shown wherever the instance is:

```bash
novak instance name tududi 1 Family tasks     # sets it on every entry of that instance; no name clears it
novak instances                                # instance 1  "Family tasks"  https://tasks.example.com/api/mcp
```

`novak add` asks for it the first time an instance is created (optional) and reuses it for the next account. It is
the `instance_name` field on each entry, beside `instance` (decision #111). The id never changes, so credentials
and entries keep their names. `novak instance org tududi 1 acme` records which organisation the instance belongs to,
the same way (optional, a label only).

**An unauthenticated or client-side tool.** If a client (Hermes, Open WebUI) should have a tool the gateway does not
front, add it in the client and let [the Clients page](#declare-what-a-client-may-have) report it. Prefer the gateway
route where there is one: it gives per-person credentials, the audit and the approval hold.

## Add a built-in gateway tool (code)

Some tools are not MCP servers but code in the gateway (`house`, `tasks`, `profile`, `mail`, `web`). Add one when it
needs the gateway's own knowledge (who is asking, the audit, the approval hold) or must boil another tool's output
down. This changes code, so it goes through a PR with tests.

1. A module in `gateway/novak_gateway/`, shaped like `tasks.py`: an `ALIAS`, a `TOOLS` list (`name`, `description`,
   `inputSchema`), a `call(...)` that returns the MCP result, and a way to say whether this caller may have it.
2. Plug it into `service.py`: create it in `Gateway.__init__`, add its tools in `list_tools`, dispatch to it in
   `call_tool`, and record it with `self.audit.record(...)`.
3. **Roles.** A role limits built-ins by name. Add the new name to `BUILTINS` in `roles.py` and map its alias in
   `_role_allows`. Without this a keyed app cannot reach it, which is the safe failure.
4. **Scope headers.** A connection can narrow what it sees with `X-Novak-Scope` and `X-Novak-Tools`. Decide whether
   your tool is opt-in (like `web__`) or on by default, and say so in the tool's description.
5. Tests in `gateway/tests/`, run with
   `cd gateway && uv run -q --with pyyaml --with pyjwt --with cryptography python -W ignore -m unittest discover -s tests`.
   Include a test that a role without the built-in is refused.
6. Document it in [gateway.md](gateway.md) and add a decision entry if it changes who can do what.

## Add a model or a role

Clients never name an engine's model. They ask the router for a **role** (`chat`, `deep`, `ha-voice`, `task`, `code`),
and `registry/engines.yaml` says which engine and model answers each role.

**Change which model serves a role.**

1. Put the model where the engine reads it. For Keyhole that is `KEYHOLE_MODELS_DIR`, and `KEYHOLE_MODEL` names the
   file's model in `.env`; for Ollama, `ollama pull <tag>`; for oMLX, the model folder plus `registry/omlx.yaml`
   (`novak omlx apply`).
2. In the deployed `engines.yaml`, change that role's `model:` to the engine's own id for it. `thinking: off` turns off
   hidden reasoning for interactive roles on engines that honour it.
3. `novak router apply` renders `router/config.yaml`; restart the router (`novak up`). It does not validate the model
   id against the engine: a wrong id shows up as the engine answering 404 at request time.
4. `novak warm` sends each model an empty request so the first real one does not wait for a load.
5. Check: `curl` the router's `/v1/models` with a client key, then send one chat request for the role.

**Add a new role** (for example `code`): add `{role: code, model: ...}` to an engine in `engines.yaml`. A role name must
be unique across every engine in the file. Then point the client at it: Open WebUI by model name, Home Assistant by the
pipeline's model, a coding tool by its own settings (`novak pi config` writes one for the Pi agent).

**Memory extraction.** Hindsight uses its own model setting, `HINDSIGHT_LLM_BASE_URL` and `HINDSIGHT_LLM_MODEL` in
`.env`. It is not a role.

**One model at a time on a GPU.** Keyhole serves one model; ingest, the extractor and chat all share it. Decision
#98 and #102 explain the cost (parking, `KEYHOLE_PARK`). A second model needs a second engine entry or a bigger card.

## Add an engine

An engine is anything that answers OpenAI-style `/v1/chat/completions`. The list of places that touch it is in
[engines.md](engines.md#the-engine-interface-and-where-an-engine-is-swapped). The short version:

1. A compose service behind its own switch (`<NAME>_ENABLED`), listed in `NOVAK_SERVICES` when it should start. Model it
   on `llama.cpp` or `keyhole` in `docker-compose.yml`.
2. Variables for its address and key (`<NAME>_BASE_URL`, `<NAME>_API_KEY`) in `.env.example`, with the key set by
   `novak secret set`.
3. An entry in `engines.yaml`: `name`, `base_url_var`, `api_key_var`, `models` (role and model).
4. `novak router apply`, then `novak up`.
5. If ingest should wait for it to be idle, add a probe in `ingest/novak_ingest/idle.py` and name it in
   `registry/ingest.yaml` `idle.probe`. Otherwise ingest may compete with chat.
6. If it replaces another engine, use the old one's `*_NETWORK_ALIAS` so clients keep their addresses.
7. Document it in `engines.md` with what you measured, and mark anything unmeasured `VERIFY`.

## Add a memory bank

A **bank** is a named memory store inside the one Hindsight container. It is a path (`/mcp/<bank>/`), not a container,
so a bank costs almost nothing. A bank is reached through a registry entry named for it, which the gateway hands to
exactly the people the entry is listed for.

**A person's own memory.**

```bash
novak add hindsight bob         # entry hindsight-bob, and bob's bank
novak gateway banks             # creates any bank the registry names but Hindsight lacks
novak up
```

**A code project or a journal.** The gateway recognises entries by name pattern, and `tool_filters` already limit each:

| Entry name | Used for | Filter in `gateway.yaml` |
|---|---|---|
| `hindsight-<name>` | a person's memory | full memory tools |
| `code-memory-<name>` | notes about code projects, for coding tools | full memory tools; the `code-memory` role narrows to `recall` and `retain` |
| `journal-<name>` | a diary the model may add to and read, not edit | `recall`, `retain`, `reflect` only |

Add one by copying the `hindsight-*` entry shape with the new name in `mcp-servers.yaml` (same URL pattern, bank name
changed, same credential variable, because every bank shares Hindsight's tenant key), list it in the person's
`entries`, and run `novak gateway banks` then `novak up`. (`novak person add NAME --bank` does the first part for a new person.)

**Safety to keep in mind.**
- The tenant key opens every bank. Give it to nothing but the gateway and the console. A client that must hold a memory
  key gets the **memory proxy** instead: set `MEMORY_PROXY_ENABLED=true`, a `MEMORY_PROXY_KEY` and `MEMORY_PROXY_BANKS`
  (the banks that key may reach), and point the client at the proxy. Hermes does this.
- Personal banks must never be on the Home Assistant pipeline; only a shared household bank is safe for voice satellites.
- The console maps a signed-in person to the bank of the same name. A bank with a different name from its person needs
  a console change (`console/src/lib/memory.ts`).
- Retiring a bank is a held action: removing the `hindsight-<name>` or `code-memory-<name>` entry retires the memory
  without erasing it.

Check: the person's recall in a client returns something they stored; the audit shows the call under their name; the
Memory page lists the bank.

## Add a person

```bash
novak person add bob --emails bob@example.com --bank   # a sign-in name, an address a trusted client may name them by, and their memory bank
novak person attach bob tududi-1-bob                 # their own accounts
novak person key bob                                 # a personal key (shown once)
```

Set where they are asked to confirm removals with `notify` in `people.yaml` (`ha`, `ticker`, `ntfy` or the review
page; see [gateway.md](gateway.md#approvals-through-ntfy)). They also need to exist in Pocket ID and, for the console,
in `registry/people.yaml` with the same name. An admin is a member of the console's admin group in Pocket ID. Check
with `novak gateway check`.

## Add a key or a role

A **key** is made for one app and has a **role**; a role only takes things away.

```bash
novak role list
novak key create bob --role code-memory --label "Editor on laptop" --expires 180d
novak key list
```

A **custom role** goes under `gateway.roles` in `gateway.yaml`: `entries` (globs over entry names), `builtin` (any of
`house`, `tasks`, `profile`, `mail`, `web`), `actions` (`read`, `append`, `modify`, `destructive`) and optionally
`tools` (globs over `<alias>__<tool>`). `after_search: approve` lets a role go on after a web search with a phone yes
(decision #103). Check it:

```bash
novak gateway check
novak role show notes-reader
```

The **Access page** shows the roles, and each person's keys with their state (never the keys). A key reaches nothing
its person does not have.

## Declare what a client may have

Hermes and Open WebUI keep tools the gateway cannot see. `novak clients report` lists them (the Clients page shows it).
To say what you expect, copy `registry/clients.yaml` into `$NOVAK_HOME/registry/` and list what is allowed per client; anything
enabled that is not listed is flagged, not changed. Without that file nothing is flagged.

To change a Hermes toolset from the console, the host helper must be on (`KONZOL_ACTIONS=true`) and your name must be in
`gateway.yaml` `admin.host_actions.people` (see [gateway.md](gateway.md#asking-the-host-to-act-the-consoles-write-path)).
Hermes' own settings can also be kept in a declared file, `registry/hermes.yaml`, with `novak hermes drift|apply|rollback`.

## Add an approval channel

Approvals reach a person through the channel named in their `notify` setting (`people.yaml`). The channels are branches of
one function, `send(...)` in `gateway/novak_gateway/notify.py`, chosen by `kind` (`ha`, `ticker`, `ntfy`, Supernotify).
To add one:

1. Add a branch for the new `kind` in `send` (and in `inform`, which sends plain notices). Raise an error with a
   plain message when its settings are missing, as the ntfy branch does.
2. Let `novak person set` write the new setting (`reconciler/people.py`), so nobody edits YAML by hand.
3. Tests in `gateway/tests/` that a notice is sent, and that a deny, a missing answer or a timeout always means no.
4. Say in [gateway.md](gateway.md) how a person answers, and whether they can from outside the tailnet.

## Add an ingest sink

Ingest turns a recording into a note, memories and proposed tasks and hands each to a **sink**. A sink is declared, not
coded: in `registry/ingest.yaml` under `ingest.sinks`, it names a gateway service and tool, never an address or a
credential, so it reaches whatever account the recording's owner has.

```yaml
- name: outline-note
  kind: note                 # note | memory | task
  enabled: true
  service: outline           # which of the owner's entries (outline-1-alice, ...)
  tool: create_document
  args: {title: "{title}", text: "{body}", publish: false}
```

The placeholders available per kind are listed in the file's own comments. Enable it only after you have seen the tool in the
owner's `tools/list`. Validate with `cd ingest && python3 -m novak_ingest check ../registry/ingest.yaml`, and run the
tests with `python3 -m unittest discover -s tests` from `ingest/`. A new **kind** of sink, or a new placeholder, is code in
`ingest/novak_ingest/sinks.py` (`GatewaySink`, `build_sinks`) with a test beside the existing ones.

## Add a console page

The console is a Next.js app in `console/`. It holds no power: it reads from the gateway or Hindsight and asks the gateway
for changes.

1. **Data lives in `src/lib/<name>.ts`.** One function fetches (from a gateway `/admin/...` path with the read key, or
   Hindsight), one parses the answer **field by field into known shapes**, so a surprise from the other side cannot
   reach the page. Do not import from `@/...` in a file the tests load; the node test runner loads it directly. Copy
   `tools.ts` and `tools.test.ts`.
2. **The page is `src/app/<name>/page.tsx`**, a server component. For an admin page, call
   `requireAdmin({revalidate: false})` and catch `AuthzError`, as `tools/page.tsx` does. Handle the three states
   `unconfigured`, `down` and `ok`.
3. **The gateway side**, if it needs a new read: a handler in `gateway/novak_gateway/server.py` checking the admin read
   key (`admin.key_sha256`), returning only what the page shows. Never send an address, a key, a hash or what a person said.
   Add a test beside `AdminToolsTests` in `gateway/tests/test_changes.py`, including one that the change key is refused.
4. **A link** from the Today page (`src/app/page.tsx`) or the layout.
5. Check: `cd console && npm test && npm run -s typecheck`. Styles use the existing classes (`list`, `row`, `pill`,
   `notice`, `meta`, `button`); every control is at least 44px tall.
6. **Shipping:** the console is a container image pinned by digest in `docker-compose.yml`. After the PR merges, the
   workflow publishes an image for the merge commit; read its digest with `docker buildx imagetools inspect
   ghcr.io/almadon/novak-konzol:sha-<commit>` and bump the pin in a PR (decision #45). Then `novak update`.

## Add a host action

A host action is a change the console asks for that needs the host: the gateway and the console never get Docker. The
fixed list is deliberately short (decision #105). To add one, change **three places** and keep them in step, because each
re-checks the others:

1. `gateway/novak_gateway/hostactions.py`: add the action to `ACTIONS` with its parameter checks, whether it needs a phone
   yes (anything that changes something does), and the title and summary the person is shown. Add a test in
   `gateway/tests/test_changes.py` (`HostActionTests`): refused for an unlisted person, refused with bad parameters,
   nothing written until the yes.
2. `reconciler/host_actions.py`: add a checker to `ALLOWED` (a strict allowlist; never pass a string to a shell), an executor,
   and a read-back where the change can be verified, restoring a copy if it does not match. Add a test in
   `reconciler/tests/test_host_actions.py` with a fake host.
3. `console/src/lib/actions.ts` and `src/app/clients/actions.ts`: a typed ask and a server action, with the same parameter
   regexes. A button on the page.

Then document it in [gateway.md](gateway.md) and add the new fact to the decision (#105) or a new entry. Run `novak up` so the
helper restarts with the new code (`novak actions stop` then `start`). Check by asking for it from the console, saying yes on
the phone, and reading the result under Requests.

### Let the console add a new kind of entry

The Catalog page offers the kinds in `ADDABLE` in `console/src/lib/catalog.ts`. A kind the console adds needs its template
in `reconciler/instances.py` (`TEMPLATES`), its checks in `_add_entry` (gateway) and `_check_add` (host helper), and its
fields in `buildAdd` and the form. Keep to kinds that need no credential in the request and no container: the rest belong
in `HOST_ONLY` with their `novak add` command.

## Checks before any PR

- The repo's tests: gateway, reconciler (`uv run -q --with pyyaml python -m unittest discover -s reconciler/tests`) and
  console (`npm test`, `npm run -s typecheck`).
- Nothing private in the diff: no real hostnames, addresses, handles, names or key-like values. Use placeholders.
- A commit subject of 72 characters or fewer in Conventional Commits form, and a CHANGELOG line under Unreleased.
- `docs/` text without em dashes; anything unverified marked `VERIFY`.
