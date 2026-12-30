# Inference engines: choosing hardware and backend

Novak's core (Hindsight, Open WebUI, the console, voice, the MCP registry)
runs on any real Docker host. The one piece that doesn't generalize for free
is inference — different hardware wants a different engine, and this doc is
where that choice is supposed to live. See decision #28 in
[decisions.md](decisions.md) for why this exists and what it replaced.

## The engine interface, and where an engine is swapped

An engine is anything that answers OpenAI-style `/v1/chat/completions` on an address the router can reach. Nothing
else in Novak knows which one it is. These are the places an engine touches the rest of the stack, so these are
the places to look when one is replaced:

| Swap point | What it holds |
|---|---|
| `registry/engines.yaml` | One entry per engine: the variables holding its address and key (`base_url_var`, `api_key_var`) and which model serves each role (`chat`, `ha-voice`, `code`, `task`, `deep`), with `thinking: off` where the engine honours it. `novak router apply` turns it into the router's `config.yaml`. |
| The engine's container, and `NOVAK_SERVICES` | An engine is a compose service behind its own switch (`LLAMACPP_ENABLED`, `KEYHOLE_ENABLED`, the `ollama` profile); a host starts only what `NOVAK_SERVICES` names (decision #94). |
| The network name | `LLAMACPP_NETWORK_ALIAS` and `KEYHOLE_NETWORK_ALIAS` let the replacement answer to the old address, so clients keep theirs. |
| The key file | llama.cpp and Keyhole read one key per client from `api-keys.txt`. Removing a line revokes it. |
| Ingest | `idle.probe` says how ingest asks whether the engine is busy (Ollama's list of loaded models, or the key proxy's activity port for Keyhole). |
| Hindsight's extraction model | `HINDSIGHT_LLM_BASE_URL` and `HINDSIGHT_LLM_MODEL` point at whichever engine you use. |
| Warming | `novak warm` sends each model an empty request after a restart so the first request does not wait. |

What each integration looked like, from the repository's own record:

- **oMLX** (decision #28's Mac side) runs natively on macOS because Metal cannot run in a Linux container. Novak
  writes its settings as oMLX's own JSON files (`novak omlx apply`), because holding oMLX's admin credential
  would undo the property that makes the appliers safe.
- **Ollama** is an ordinary container with the GPU device passed through, plus a small `warmup` container that
  loads the models after a restart.
- **llama.cpp** (decision #97) is an optional container with one API key per client, on a network name that older
  clients can keep using.
- **Keyhole** (decision #98) took llama.cpp's place without a client change. It accepts one key, so a small key
  proxy sits in front, reads the same key file, and keeps llama.cpp's address and port. Parking
  ([decision #102](decisions.md)) and the activity port for ingest came after.

## The contract

An engine is anything that serves an OpenAI-compatible
`/v1/chat/completions` endpoint. That's the whole requirement. Novak's
router (`router/config.yaml`, decision #21/#23) only ever talks to an
`api_base` — it has no idea what's behind it, and it needs no idea. This is
deliberate, not incidental: it's what makes the rest of this doc possible
without touching the router at all.

Four engines are documented. oMLX and Ollama are siblings, chosen per host
by what its hardware does well. llama.cpp is an optional container for an AMD
GPU, and Keyhole can take its place there (decisions #97 and #98). The
household deployment runs Keyhole, with llama.cpp kept as the fallback.

## oMLX — Apple Silicon, native

Runs directly on macOS (Metal/MLX can't run in a Linux container, which is
why this one isn't Dockerized like everything else). Settings, model
choices, and the RAM-budget reasoning for a specific machine:
[omlx-settings.md](omlx-settings.md).

Good fit for: any model that fits comfortably in the host's unified memory,
where a Mac is already part of the household's hardware anyway.

## Ollama — Linux, Vulkan or ROCm

Runs as an ordinary container — confirmed directly, `--device=/dev/dri`
passthrough with no vendor plugin required for AMD hardware. On RDNA4
specifically (checked directly against a real RX 9060 XT): Vulkan
(`OLLAMA_VULKAN=1`) beats ROCm and needs no `HSA_OVERRIDE_GFX_VERSION`
workarounds. `OLLAMA_MAX_LOADED_MODELS` / `OLLAMA_NUM_PARALLEL` give the
same multi-model, multi-user behavior oMLX's own TTL/profile system does,
natively. Full reasoning, real numbers, and the compose file:
[ollama-settings.md](ollama-settings.md).

Good fit for: a Linux box with a discrete GPU, especially one already
running other services — no VM, no exclusive GPU ownership required, so the
card stays usable by anything else on the same host.

VERIFY before treating as settled: real generation numbers exist for two
model sizes on one specific card (RX 9060 XT, 16GB) — `qwen3:4b` at 94.8
tok/s, `qwen3:14b` at 32.6 tok/s, both fully VRAM-resident. Numbers on
different hardware will differ; re-measure rather than assume.

## llama.cpp in its own container

For a `llama-server` that Novak does not run, on its own Docker network. In `.env`, set `ENGINE_NETWORK` to
that network, `ENGINE_NETWORK_EXTERNAL=true` and `LLAMACPP_BASE_URL=http://<container>:<port>/v1`, then
`novak secret set LLAMACPP_API_KEY`. In `registry/engines.yaml`:

```yaml
engines:
  - name: llamacpp
    base_url_var: LLAMACPP_BASE_URL
    api_key_var: LLAMACPP_API_KEY
    models:
      - {role: chat, model: "<id from /v1/models>", thinking: off}
      - {role: deep, model: "<id from /v1/models>"}
      - {role: task, model: "<id from /v1/models>", thinking: off}
```

Then `novak router apply` and `novak up`. Several roles may share one model: clients keep their names and
nothing extra loads. llama.cpp honours `thinking: off`.

## Keyhole, in place of llama.cpp

[Keyhole](https://github.com/iTroy0/Keyhole) runs one Qwen mixture-of-experts model on an AMD GPU (Vulkan)
and keeps the experts that do not fit in VRAM in RAM. See decision #98 for why it is here.

Measured on an RX 9060 XT (16 GB) with Keyhole 0.1.27 and Qwen4-35B-A3B `UD-Q4_K_M`, the same prompts on
both engines:

| | llama.cpp | Keyhole |
|---|---|---|
| Writing, tokens a second | 28 to 35 | 89 to 107 |
| First word, new 17,000-token prompt | 35 s | 15 s |

Limits:

- One model, and one request at a time.
- Sampling is the model's own: a request's temperature is ignored.
- A JSON schema is asked for, not enforced. Ten of ten replies were valid on the model above.
- llama.cpp's built-in web chat page is not there.
- A young project, and its Linux build is called a preview.

### Setting it up

1. Download the Linux release from Keyhole's releases page, check it against the published SHA-256, and
   unpack it. Set `KEYHOLE_APP_DIR` to the folder that holds `keyhole-cli`.
2. Set `KEYHOLE_MODELS_DIR`. Keyhole's `docs/setup.md` lists the folder and file names it expects. The
   vision file is `mmproj-F16.gguf`, not the BF16 one llama.cpp can use.
3. If the model files are links into another folder, such as a Hugging Face cache, set `KEYHOLE_SOURCE_DIR`
   to that folder. It is mounted at `/hf`, so the links must point there.
4. Set `KEYHOLE_DATA_DIR`, then `LLAMACPP_ENABLED=false` and `KEYHOLE_ENABLED=true`, and run `novak up`.

Clients need no change. The `keyhole` service takes llama.cpp's address, port and network name from
`LLAMACPP_BIND`, `LLAMACPP_PORT` and `LLAMACPP_NETWORK_ALIAS`, and accepts the keys in llama.cpp's
`api-keys.txt`. If clients used the name `llamacpp` and no alias is set, set `KEYHOLE_NETWORK_ALIAS=llamacpp`.
The router keeps its `llamacpp` engine entry: Keyhole answers to whatever model name a request gives.

If `NOVAK_SERVICES` is set, name `keyhole` and `keyhole-engine` in it in place of `llamacpp`. With ingest
on, also set `idle.probe: keyhole` ([ingest.md](ingest.md)).

To go back, set `KEYHOLE_ENABLED=false` and `LLAMACPP_ENABLED=true`, and run `novak up`.

### Keys

Keyhole accepts a single key, so `keyproxy/proxy.py` stands in front of it. It checks a request against
`api-keys.txt` and forwards it with Keyhole's own key, which is made on first start and kept in
`KEYHOLE_DATA_DIR`. Remove a line from the file to revoke that key; no restart is needed. Keyhole itself is
on a network with no route out, reachable only by the proxy.

## Same model role, different engine — this is the point

The router doesn't care which engine answers `chat`, `deep`, or `ha-voice`
— it's just a `model_name` → `api_base` mapping. Nothing stops different
roles pointing at different engines simultaneously, which is exactly what
this household runs: `chat` and `deep`'s smaller tiers on Ollama/Spire
(fast, fits VRAM cleanly), while a model too large for that card
(Qwen3.8-27B, confirmed not fitting RX 9060 XT's 16GB — see decision #28)
stays on oMLX on a Mac instead, because that's the hardware it actually
fits.

This is a real, working `router/config.yaml` shape, not a hypothetical:

```yaml
model_list:
  - model_name: chat
    litellm_params:
      model: openai/qwen3:14b
      api_base: http://spire.tailnet-name.ts.net:11434/v1
      api_key: none
  - model_name: deep
    litellm_params:
      model: openai/hf.co/unsloth/Qwen3.8-27B-GGUF:UD-Q4_K_M
      api_base: http://mac-host.tailnet-name.ts.net:8000/v1
      api_key: os.environ/OMLX_API_KEY
```

(Illustrative. The shipped way to write this is `registry/engines.yaml`, above.)

## Choosing at setup time

Engines are declared in `registry/engines.yaml`, the same pattern `registry/mcp-servers.yaml` uses for MCP
servers: one entry per engine, applied with `novak router apply` and checked by drift. `NOVAK_SERVICES` and the
engine's own switch say which engine containers start. What is still manual is the first choice: `bootstrap.sh`
and the `novak` setup flow were written for macOS and oMLX and do not yet ask which engine you use, so on Linux
you set the engine's variables in `.env` by hand (see the sections above).

## Adding another engine

Nothing here is oMLX/Ollama-specific in principle. Any engine that speaks
OpenAI-compatible `/v1/chat/completions` qualifies — vLLM, a raw
`llama-server`, a hosted-but-self-controlled endpoint, whatever fits the
hardware in question. Give it its own settings doc (sibling to
`omlx-settings.md` and this one), add it to `registry/engines.yaml`,
and it's a real Novak engine — no code in the router itself changes.

## A real gotcha when adding a model to Open WebUI (decision #38)

Every model preset Open WebUI creates for a router role has two
capabilities — **Builtin Tools** and **Memory** — that must be turned off
by hand (Admin Settings → Models → that model → Capabilities). Found the
hard way, live through the actual chat UI: either one makes Open WebUI's
backend construct its own `role: system` message ahead of the user's, and
`persona_hook.py` (decision #21) trusts any client-sent system message
over its own default — so the persona silently never gets injected, and
the model answers as its bare self ("I am Qwen...") with Open WebUI's own
tool-agent framing leaking through instead. A `curl` straight at the
router will not catch this; it bypasses Open WebUI's per-model settings
entirely. See decision #38 for the full symptom and fix.
