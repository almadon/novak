# Hermes Agent and llama.cpp in the stack

Both are optional. Once enabled, `novak up`, `down`, `update` and `adopt` cover them (decision #97).

## Settings

| Setting | Meaning |
|---|---|
| `LLAMACPP_ENABLED`, `HERMES_ENABLED` | `true` to run each one |
| `LLAMACPP_BIND`, `HERMES_BIND` | Address to publish on, this host's Tailscale IP for example |
| `LLAMACPP_PORT`, `HERMES_PORT` | 13421 and 13420 by default |
| `LLAMACPP_CONFIG_DIR` | Holds `api-keys.txt`, one key per line |
| `LLAMACPP_MODELS_DIR`, `LLAMACPP_CACHE_DIR` | `models.ini` and downloaded models |
| `HERMES_DATA_DIR` | Everything Hermes keeps |
| `NOVAK_SERVICES` | If set, add `llamacpp hermes` |

The llama.cpp service assumes an AMD GPU (`/dev/kfd`, `/dev/dri`). Keyhole can take its place: see
[engines.md](engines.md).

`novak backup` does not include either data directory. Back them up separately.

## Moving existing containers in

Do this on the host, in this order. Keep the old containers' templates so you can go back.

1. Put the settings above in `.env`, pointing the directories at the ones the containers already mount, and
   set the container names to the old ones so other containers still find them.
2. Copy the secrets across **while the old container still exists**. Nothing is printed:

   ```bash
   for pair in HERMES_API_SERVER_KEY:API_SERVER_KEY HERMES_DASHBOARD_PASSWORD:HERMES_DASHBOARD_BASIC_AUTH_PASSWORD HERMES_DASHBOARD_AUTH_SECRET:HERMES_DASHBOARD_BASIC_AUTH_SECRET; do docker inspect Hermes-Agent --format '{{range .Config.Env}}{{println .}}{{end}}' | sed -n "s/^${pair#*:}=//p" | novak secret set "${pair%%:*}"; done
   ```

3. Stop and remove the old containers, and turn off their autostart.
4. `novak up`.

## Addresses change

Without their own Tailscale, both are reached on the host's address and the ports above.

- Anything that used the llama.cpp container's tailnet name needs the new address. The same reverse proxy can
  serve it (`llm.example.com` to `LLAMACPP_BIND:LLAMACPP_PORT`): leave response buffering off and allow long
  timeouts, since answers stream and a cold model load takes a while.
- In Hermes, `webapp.host` must be `0.0.0.0` and `webapp.public_url` the new address.
- A single sign-on login needs HTTPS and the new callback address registered with the provider. Put your
  reverse proxy in front: a name such as `hermes.example.com` that resolves to the host's Tailscale IP,
  forwarding to `HERMES_BIND:HERMES_PORT` with WebSockets allowed, and use that name as `webapp.public_url`.
- Hermes reaches the gateway at `http://gateway:8000/mcp`.
