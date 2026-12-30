# Novak documentation

Everything explanatory lives here, and the project's front door is the [README](../README.md). Two kinds of file sit outside this
directory on purpose:

- [`prompts/`](../prompts/novak-chat.md) — the assistant's personas. Those are
  **content the system uses**, not documentation about it, and something will
  eventually read them to configure clients.
- [`registry/`](../registry/mcp-servers.yaml) — declarative inputs the
  reconciler applies. Same reasoning: data, not prose.

## Start here

| | |
|---|---|
| [Where this got to](STATE.md) | Current state and open problems. **Read first if picking this up.** |
| [Deploy checklist](deploy-checklist.md) | The real setup instructions, in the order you do them |
| [How memory works](how-memory-works.md) | What "memory" actually means, in plain language |
| [What sets Novak apart](what-sets-novak-apart.md) | Why build it this way, and what it costs |
| [CLI reference](cli.md) | Every `novak` command |

## Going deeper

| | |
|---|---|
| [Architecture](architecture.md) | How the pieces fit, and why each is where it is |
| [Identity (proposal)](identity.md) | One person, their own credentials everywhere: what carries identity today, the gateway, and the plan |
| [Decisions](decisions.md) | Every significant choice, with reasoning and cost |
| [Agent capability decision tree](agent-capability-decision-tree.md) | Evaluating Claude Code, OpenCode, and similar: risk, RBAC, where each one runs |
| [Security](security.md) | Secrets, permissions, and what the risks actually are |
| [Running without a keyboard](headless-operation.md) | How the host comes back after a reboot or a power cut, and what to back up |
| [Novak on macOS](macos.md) | What differs on Apple Silicon, including the FileVault trade-off |

## Setting up the parts

| | |
|---|---|
| [Inference engines](engines.md) | Choosing hardware and backend: oMLX, Ollama, llama.cpp, Keyhole, or another |
| [oMLX settings](omlx-settings.md) | Which models, how to tune them, and the profiles |
| [Ollama settings](ollama-settings.md) | The Linux/RDNA4 path — real numbers, the same reasoning treatment as oMLX's |
| [Ingest](ingest.md) | Optional extension: recordings in, notes and proposed tasks out, only while the models are idle |
| [Gateway](gateway.md) | Optional: one MCP endpoint that knows who is asking, with removals confirmed and everything logged |
| [Hermes and llama.cpp](hermes-and-llamacpp.md) | The optional agent front end and model server, and limiting Hermes' memory to some banks |
| [Pi](pi.md) | A terminal coding agent pointed at the router, with its editing rules |
| [Memory setup](memory-setup.md) | Standing up the memory backend |
| [Home Assistant](home-assistant.md) | Voice setup |
| [Reverse proxy](proxy.md) | TLS on the LAN via a proxy you run elsewhere, plus the portal: Novak's own, scoped to one page |
| [Wake word](wakeword.md) | Teaching it to answer to "Hey Novak" |

## Conventions

| | |
|---|---|
| [Commit style](commit-style.md) | Conventional Commits, enforced by a hook |
| [Credits](credits.md) | Whose software this is built from |
| [conformIT audit](conformit-audit.md) | Where Novak diverges from the shared engineering standard |
