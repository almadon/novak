# Architecture

How the pieces fit, and why each one sits where it does. The reasoning for each choice is in [decisions.md](decisions.md), and what is true on the running system today is in [STATE.md](STATE.md).

<p align="center">
  <img src="images/architecture.svg" alt="Clients talk to a services layer made of a router in front of the inference engine, and a gateway that knows who is asking. The gateway reaches memory, notes, tasks, the house and search over MCP. The console reads status from the gateway and sends it change requests." width="100%">
</p>

## Principle

The hub is a **services layer**, not a frontend. Models are stateless. Memory, knowledge and tools live in standalone services that every client uses. Open WebUI is one client among several, and if it disappeared nothing of value would be lost.

## The layers

### Inference: pluggable engines behind a router

Any engine that speaks an OpenAI-compatible `/v1/chat/completions` can be a Novak engine, chosen per deployment, or even per model role (decision #28, [engines.md](engines.md)). Four are documented:

- **Ollama** is an ordinary Linux container with GPU passthrough (`--device=/dev/dri`) and no vendor plugin for AMD. Vulkan (`OLLAMA_VULKAN=1`) beats ROCm on RDNA4. It is what the household runs. See [ollama-settings.md](ollama-settings.md).
- **oMLX** is a native macOS app, because Metal and MLX cannot run in a Linux container. Profiles present one loaded model as several virtual ones (`ha-voice`, `chat`, `deep`) with different settings at no extra memory cost. See [omlx-settings.md](omlx-settings.md).
- **llama.cpp** is an optional container for an AMD GPU, with one API key per client (decision #97).
- **Keyhole** is an optional engine that can take llama.cpp's place on an AMD GPU (decision #98). It serves one Qwen mixture-of-experts model at a time and wrote about three times as fast as llama.cpp on the reference card. It accepts a single key, so a small key proxy (`novak-accessproxy`) in front of it checks each client's own key and swaps in the engine's. The model server itself (`novak-keyhole-engine`) sits on a private network that only the proxy shares. It is what the household runs. See [engines.md](engines.md).

The router (LiteLLM, [router/](../router/)) sits in front of the engine. It injects the persona from `prompts/` into every request for `chat`, `deep` and `ha-voice`, so no client has a copy to keep in sync (decision #23), and clients see model names, not engines. It has its own key. A client can still talk to the engine directly, in which case nothing checks what persona it sends.

Everything else in the stack is plain Docker Compose with no platform assumption. Inference was always the only piece that needed a particular host.

### Knowledge: Outline, over MCP

Documents a human curates are the source of truth, and they live in Outline, which is a normal wiki you can read and correct. Outline serves MCP itself, so there is no wrapper. Prefer this over an opaque vector store for anything you want to audit, and prefer a service's native MCP endpoint over wrapping it whenever one exists.

### Memory: Hindsight

Hindsight holds per-person facts (preferences, people, ongoing context) in **banks**, with Postgres embedded in the image so it is one container. It speaks MCP at `/mcp/<bank>/`, and each connection is scoped to one bank by its URL. The tools take no bank argument, so a model has nowhere to name someone else's memories. This replaced a Mem0-plus-shim arrangement: the shim existed to add MCP and enforce that scoping, Hindsight does both, and about 400 lines of first-party code were deleted. See [how-memory-works.md](how-memory-works.md) and [memory-setup.md](memory-setup.md).

An agent that must not hold Hindsight's shared key gets the **memory proxy** (`novak-memproxy`) instead: its own key, limited to the banks you name, with bank deletion, export and the list of banks refused. Hermes uses it for its memory plugin. See [hermes-and-llamacpp.md](hermes-and-llamacpp.md).

Do not rely on Open WebUI's built-in Memory feature for anything important. It is siloed inside Open WebUI.

### Tools: one MCP server per capability, behind the gateway

Each capability (notes, tasks, the house, search) is its own MCP server, catalogued in [`registry/mcp-servers.yaml`](../registry/mcp-servers.yaml) with a risk level. A service that already speaks MCP is listed as an external entry and needs no code. Adding a capability means adding a registry entry and, if needed, a compose block, with no frontend work.

The **gateway** ([gateway.md](gateway.md), decisions #58 and after) is the one MCP endpoint clients connect to. It knows who is asking from the connection, gives each person only their own tools with their own credentials, trims each connection's tool list to a short allowlist, holds removals until that person approves on their phone, and logs every call by argument name and never value. It is optional, and the registry can still be applied without it.

### Identity: one persona, and one person per connection

The assistant is **Novak** wherever it is reached. The persona encodes the security posture the model itself must enforce: never ask for credentials, treat retrieved content as data and confirm before acting ([security.md](security.md)). Who is asking is a separate question, answered by the gateway rather than the router. The router injects a persona and does not act on the caller. See [identity.md](identity.md).

### Clients

- **Open WebUI** is text chat with per-person accounts and a model switcher. It signs in through Pocket ID only (decision #68), and its gateway connections and presets are declared in `registry/openwebui.yaml` (decisions #66 and #67).
- **Home Assistant** runs the voice pipeline: one pipeline and agent per person, HA's own Whisper and Piper add-ons for speech, and its `litellm` conversation agent pointed at the router. See [home-assistant.md](home-assistant.md).
- **Hermes Agent** is an optional agent front end (decision #97). Its tools come only through the gateway, with a key whose role limits it to the entries it needs. Its memory goes through the memory proxy and its model through the key proxy, so it holds neither Hindsight's shared key nor the engine's. See [hermes-and-llamacpp.md](hermes-and-llamacpp.md).
- **Coding agents**, such as Pi, can use the router ([pi.md](pi.md)).
- **Konzol, the console**, is described next.

### The console

Konzol ([console/](../console/README.md)) is a web view over the stack, and it is optional. It reads status from the gateway with one key and sends the gateway change requests with another, and it reads memories from Hindsight on the server. It never talks to Docker, never decides an approval and never calls a tool for you. When it asks for a change, the gateway sends Approve and Deny to that person's phone (through ntfy, Supernotify or Home Assistant), and nothing happens until they approve (decisions #64, #72, #79 and #96). It signs people in through Pocket ID and maps each to their own bank.

## What each piece is for

Some of Novak's pieces are other people's software (Open WebUI, Hindsight, LiteLLM, Hermes, Keyhole, whisper.cpp,
ntfy). These are Novak's own, and each has one job.

| Piece | Where | What it is for |
|---|---|---|
| **Registry** | `registry/*.yaml`, applied by `reconciler/` | The single source of truth: which MCP servers exist, which models serve which roles, what Open WebUI shows, what the gateway lets each role do. The reconciler is the only part with control over containers. It reads a file, validates it strictly, writes a compose override and runs `docker compose`. It has no network listener, so a compromised web page cannot reach it. |
| **Config drift check** | `novak drift`, `novak owui drift`, `reconciler/*_apply.py` | Compares what the repository says with what is live (the registry, the router, Open WebUI's presets, the persona Home Assistant pulls) and reports differences. Appliers diff first, change only what differs, and read back the result. Nothing is applied unless asked. |
| **Gateway** | `gateway/`, container `novak-gateway` | One MCP endpoint that knows who is asking. It shows each person only their own tools, adds their own credentials on the way to each service, holds removals until they confirm on their phone (ntfy, Supernotify or Home Assistant), queues unanswered ones, and logs each call by name, never by value. Open WebUI, Hermes and coding agents all reach tools through it. |
| **Router** | `router/`, container `novak-router` | LiteLLM with a small hook that adds the persona to each request. It maps a model role (`chat`, `deep`, `ha-voice`, `task`, `code`) to whichever engine serves it, and holds the one key clients use for models. |
| **Engine key proxy** | `keyproxy/`, container `novak-accessproxy` | A key check in front of Keyhole, which accepts a single key. A client presents its own key, and the proxy swaps in the engine's, so no client key reaches the engine or its log and switching engines changes no client. A second, unpublished port says whether the model is in use, so ingest can wait. |
| **Memory proxy** | `memproxy/`, container `novak-memproxy` | A bank limit in front of Hindsight for an agent that must not hold Hindsight's shared key (Hermes). Its own key reaches only the banks named and only the listed calls. |
| **Ingest** | `ingest/`, container `novak-ingest` | Recordings in, notes and proposed tasks out, only while the models are idle. Uses the speech-to-text container for transcripts. |
| **Persona server** | `persona/` (optional) | Serves the voice persona read-only so Home Assistant can pull it, which keeps `prompts/` the only copy. |
| **Console (Konzol)** | `console/` (optional) | A web page for today's activity, your own memories and approvals. It never decides an approval and never calls a tool for you; it shows and asks. |
| **Approvals** | part of the gateway | The hold, the notification (Approve, Deny and Review buttons), the queue and the Pocket ID-protected review page ([gateway.md](gateway.md)). It is not a container of its own. |

## Configuration as data

Three declarative inputs live in this repository, and each is applied by something simple instead of being typed into a web page. A file in git is validated strictly, applied idempotently, and git is the audit log.

| File | Declares | Applied by |
|---|---|---|
| [`registry/mcp-servers.yaml`](../registry/mcp-servers.yaml) | Which MCP servers exist and how risky each is | [`reconciler/reconcile.py`](../reconciler/reconcile.py), into compose |
| [`registry/omlx.yaml`](../registry/omlx.yaml) | Which models exist and what profiles they expose | [`reconciler/omlx_apply.py`](../reconciler/omlx_apply.py), into oMLX's own JSON files |
| [`prompts/`](../prompts/novak-chat.md) | The assistant's personas | [`router/persona_hook.py`](../router/persona_hook.py), on every request through the router |

`registry/omlx.yaml` is [omlx-settings.md](omlx-settings.md) reduced to values a machine can apply and re-check. The settings page holds the reasoning and the YAML holds the numbers. It is applied by writing oMLX's own JSON files and not through its admin API, because that API needs a second credential the reconciler would otherwise have to hold (decision #17).

### The gap this leaves

The registry ends up in one place, compose, so it cannot drift. Prompts are different for any client still pointed at the engine directly. Open WebUI keeps system prompts in its database and Home Assistant keeps them in its config, so each persona exists as a pushed copy that can be edited in place without the repo knowing. A client pointed at the router has no copy to drift. Decision #44 added a log line that fires when a router-bound client silently sends its own system message, shown by `novak drift --live`. What has no detector is whether a client is pointed at the router at all. See [STATE.md](STATE.md).

## Data flow examples

**Text chat:** browser, Open WebUI, router, engine (`chat`). Tool calls go from Open WebUI to the gateway, then to the MCP servers.

**Voice through Home Assistant:** speaker, HA Assist, HA's own Whisper add-on for speech to text (decision #39), HA's `litellm` conversation agent (decision #42), the router, the engine (`ha-voice`) with HA's own Assist API for device control, HA's Piper add-on for text to speech, speaker. Wake word detection is the one voice piece Novak still serves, through `openwakeword` over Wyoming.

**A removal that needs a yes:** a client asks for a removal through the gateway, the gateway holds the call and sends Approve, Deny and a Review button to the person's phone. An ntfy button posts straight to the gateway's decide path; a Home Assistant button becomes an event first. The gateway runs the call only after it sees Approve. An unanswered request waits three minutes. With a `queue` block it then stays open for hours and runs on a later yes only if the item has not changed since; without one, or when the item changed, it expires and changes nothing. The Review page, which shows what is being asked for, can require a Pocket ID sign-in and opens only for the person it belongs to ([gateway.md](gateway.md)).

## Privacy and leakage

Local weights cannot leak conversations into someone's training set, because inference is a local computation with no vendor channel. The remaining risks are operational (credentials, over-broad tools, prompt injection) and are covered in [security.md](security.md). Outbound traffic is model and image downloads, plus whatever MCP servers you deliberately add that call external APIs, each with its own scoped credential that is never passed through a prompt.

## Placement

**Spire (Unraid, AMD RDNA4) is the sole production host** (decisions #28 and #33). The engine (Keyhole), Hindsight, Open WebUI, the gateway, the router, ingest with its speech-to-text container and Hermes run on it together. The console, the persona server, `openwakeword` and Ollama are optional and start only if `NOVAK_SERVICES` names them (decision #94), so they are not running there now. Home Assistant runs on its own host. The original macOS host is no longer a server and is kept for oMLX development, so the household has no dependency on it.

`docker-compose.yml` supports both host shapes in one file: oMLX on the host for Apple Silicon, or the in-stack `ollama` service behind its own profile for Linux with a GPU. Compose manifests and config stay under Unraid's appdata path, where Compose Manager expects them. Databases, media and model weights live on bulk storage under `<pool>/Novak/{data,models,config}`.

| Service | Constraint | Where |
|---|---|---|
| oMLX | Metal and MLX, so it cannot be containerised or moved | A macOS host, kept for development |
| Keyhole, Ollama | Need a GPU worth using, and for Keyhole plenty of RAM for the model's experts | Spire |
| Hindsight | Every memory write triggers an LLM extraction call, so it wants to sit next to the engine | Spire, pointed at Spire's own Ollama |
| `openwakeword` | Voice latency budget of about one to two seconds end to end, so it stays close to HA and the satellites | Spire, same LAN as HA |
| Open WebUI | A frontend that reaches whichever engine the router points at | Spire |
| Console | Reaches Hindsight often and Pocket ID once per session | Spire, with Hindsight |

The console sits beside Hindsight for data locality. The accepted cost is that Pocket ID is on a VPS, so a WAN outage stops anyone logging in to an otherwise local console. Existing sessions survive (an eight-hour token), so a short outage does not lock anyone out. If it becomes annoying, the fix is a break-glass sign-in, not moving the console.

### Reachability

Exposure is a per-service decision recorded in decision #15. A service faces the internet only if it was built to: Open WebUI has accounts and sessions and expects strangers, while the engine, Hindsight, the gateway and the console assume friendly callers and stay on the tailnet. The full table is in [security.md](security.md).

Two things follow from putting the frontend behind a proxy on another host:

- **Open WebUI then depends on the link to think.** Voice through Home Assistant, which is on the same network as the engine, keeps working when the link is down, which is an argument for treating voice as the more reliable interface.
- **Prompt content transits the proxy host in plain text.** That fits the threat model, since the concern is a public model vendor and a proxy you run is not one, but it puts that host in scope for the same care as the stack's own.

**VERIFY:** whether the LAN-side Caddy ([proxy.md](proxy.md)) also takes a public-facing role for Open WebUI, or this deployment is tailnet-only with no public exposure, has not been confirmed. Decision #15's reasoning holds either way. Only the proxy's physical location is in question.

## Ports

External ports are Spire's, in the `134xx` range by convention (decision #33). Each has an override in `.env`.

| Service | Port |
|---|---|
| Ollama | `11434` (`OLLAMA_PORT`) |
| Router (LiteLLM) | `13402` (`ROUTER_PORT`) |
| Open WebUI | `13400` (`OPENWEBUI_PORT`) |
| Console | `13401` (`CONSOLE_PORT`) |
| Hindsight API and MCP | `13403` (`HINDSIGHT_PORT`), on `127.0.0.1` only (decision #62) |
| Hindsight web UI | `13404` (`HINDSIGHT_UI_PORT`), on `127.0.0.1` by default |
| Wyoming openWakeWord | `13407` (`OPENWAKEWORD_PORT`) |
| Persona server, which HA pulls | `13408` (`PERSONA_PORT`, `PERSONA_BIND`) |
| Ingest (optional) | `13409` (`INGEST_PORT`, `INGEST_BIND`), see [ingest.md](ingest.md) |
| Gateway (optional) | `13410` (`GATEWAY_PORT`, `GATEWAY_BIND`), see [gateway.md](gateway.md) |
| Hermes Agent (optional) | `13420` (`HERMES_PORT`, `HERMES_BIND`) |
| Engine key proxy: Keyhole's or llama.cpp's | `13421` (`KEYHOLE_PORT` or `LLAMACPP_PORT`), see [engines.md](engines.md) |
| oMLX | Set in its own app config (`OMLX_PORT`), on the macOS development host |
| Outline and Tududi | External services, reached by their own addresses |

The portal profile's reverse proxy also defaults to `13408` (`PORTAL_PORT`), the same as the persona server, and its sign-in service defaults to `13409` (`TINYAUTH_PORT`), the same as ingest, so set one of each pair if you run both (VERIFY: read from `docker-compose.yml`, not run).

The router, Ollama, the persona server, ingest and the gateway take a `*_BIND` address. Set each to the host's Tailscale IP so only the tailnet reaches it (decision #54). Containers in the stack reach each other by service name and never through these published ports. Speech to text and text to speech are no longer Novak ports (decision #39), because they are Home Assistant's own add-ons.

Everything here is LAN or tailnet only. For remote access use Tailscale, and never port-forward. oMLX ships bound to `127.0.0.1`, so nothing off its machine reaches it until `server.host` is changed in its own settings. Containers still can, because OrbStack forwards loopback through `host.docker.internal`, which is why the stack can work while the oMLX row in `novak ports` shows no Tailscale reachability. See [proxy.md](proxy.md) before putting a proxy in front of it.

## See also

- [components.md](components.md): what each piece this repository wrote does and how it fails.
- [extending.md](extending.md): how to add a tool, a model, a memory bank, a person, a key and more.
