#!/usr/bin/env bash
# Start (or update) the stack. Secrets come from scripts/lib/secrets.sh —
# macOS Keychain items named "novak/<VAR>" on Darwin, real values directly
# in .env on Linux (no OS keychain to use headlessly there). Add one with
# `novak secret set <VAR>` on either platform; see that file for the
# underlying mechanism and why the two platforms differ.
set -euo pipefail
# Some hosts log root in with umask 000 (Unraid does), which left the settings that decide who may do what,
# and the code the containers run, writable by anyone. Secrets narrow this further themselves.
umask 022

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export REPO_DIR
# shellcheck source=lib/ui.sh
source "$REPO_DIR/scripts/lib/ui.sh"
# shellcheck source=lib/rev.sh
source "$REPO_DIR/scripts/lib/rev.sh"

PLATFORM="$(uname -s)"

# Runtime lives outside the checkout. The repo holds definitions; NOVAK_HOME
# holds this deployment's config, data and generated files — so `git pull`
# never fights a running stack, and the checkout stays clean.
if [ -z "${NOVAK_HOME:-}" ]; then
  if [ "$PLATFORM" = "Darwin" ]; then
    NOVAK_HOME="$HOME/.novak"
  elif [ -f /boot/config/novak/novak_home ]; then
    NOVAK_HOME="$(cat /boot/config/novak/novak_home)"
  else
    ui_err "NOVAK_HOME is not set, and no /boot/config/novak/novak_home marker"
    ui_hint "exists to default it from. Run scripts/bootstrap-unraid.sh once,"
    ui_hint "or export NOVAK_HOME explicitly."
    exit 1
  fi
fi

# Seed on first run. Existing files are never overwritten: your config and your
# registry belong to you once created.
mkdir -p "$NOVAK_HOME/registry" "$NOVAK_HOME/wakeword/models"
# The console may write exactly one place in the registry: profiles/ (decision #79). It runs as uid 1001,
# so that folder is handed to it where we are allowed to (Linux, as root); the rest stays read-only.
mkdir -p "$NOVAK_HOME/registry/profiles"
[ "$(id -u)" = "0" ] && chown 1001 "$NOVAK_HOME/registry/profiles" 2>/dev/null || true
if [ ! -f "$NOVAK_HOME/.env" ]; then
  cp "$REPO_DIR/.env.example" "$NOVAK_HOME/.env"
  ui_seeded "$NOVAK_HOME/.env" "(from .env.example: fill it in before this will start)"
fi
if [ ! -f "$NOVAK_HOME/registry/mcp-servers.yaml" ]; then
  cp "$REPO_DIR/registry/mcp-servers.yaml" "$NOVAK_HOME/registry/mcp-servers.yaml"
  ui_seeded "$NOVAK_HOME/registry/mcp-servers.yaml" "(edit it there, not in the repo)"
fi

for f in people.yaml gateway.yaml openwebui.yaml; do
  if [ ! -f "$NOVAK_HOME/registry/$f" ]; then
    cp "$REPO_DIR/registry/$f" "$NOVAK_HOME/registry/$f"
    ui_seeded "$NOVAK_HOME/registry/$f" "(edit it there, not in the repo)"
  fi
done
if [ ! -f "$NOVAK_HOME/registry/ingest.yaml" ]; then
  cp "$REPO_DIR/registry/ingest.yaml" "$NOVAK_HOME/registry/ingest.yaml"
  ui_seeded "$NOVAK_HOME/registry/ingest.yaml" "(edit it there, not in the repo)"
fi

cd "$NOVAK_HOME"
ENV_FILE="$NOVAK_HOME/.env"

# Every secret the stack needs. Anything listed here that is missing from both
# the secret store and .env will fall back to the .env.example placeholder,
# which is why the check below exists — a console running with
# AUTH_SECRET=changeme is worse than one that refuses to start.
# shellcheck source=lib/vars.sh
source "$REPO_DIR/scripts/lib/vars.sh"
# shellcheck source=lib/secrets.sh
source "$REPO_DIR/scripts/lib/secrets.sh"

# Linux keeps secrets in secrets.env beside .env (decision #69); create it empty and private so
# the first `novak secret set` has somewhere to write. macOS uses the Keychain and has no such file.
_secrets_env_file=""
if [ "$PLATFORM" != "Darwin" ]; then
  [ -f "$(secrets_file)" ] || (umask 077; : > "$(secrets_file)")
  chmod 600 "$(secrets_file)" 2>/dev/null || true
  _secrets_env_file="$(secrets_file)"
  # A secret still in .env (an install from before secrets.env, or a fresh copy of .env.example)
  # moves across now, so no manual step is needed after an update. Prints names, never values.
  _moved="$(secrets_migrate 2>&1)" || ui_warn "could not move every secret out of .env: run 'novak secret migrate'"
  if [ -n "$_moved" ]; then
    ui_section "🔐" "Secrets file"
    ui_ok "$(printf '%s\n' "$_moved" | grep -c '^moved') secret(s) moved from .env to $(secrets_file)"
    [ "${NOVAK_VERBOSE:-}" = "1" ] && printf '%s\n' "$_moved" | while read -r _l; do ui_dim "$_l"; done
  fi
fi

loaded_secrets=()
for var in "${SECRET_VARS[@]}"; do
  if val="$(secret_get "$var")" && [ -n "$val" ]; then
    export "${var}=${val}"
    loaded_secrets+=("$var")
  fi
done
ui_section "🔐" "Secrets"
if [ "$PLATFORM" = "Darwin" ]; then _secret_src="the Keychain"; else _secret_src="$(secrets_file)"; fi
ui_ok "${#loaded_secrets[@]} loaded from ${_secret_src}"
if [ "${NOVAK_VERBOSE:-}" = "1" ]; then
  for var in "${loaded_secrets[@]}"; do ui_dim "🔑 ${var}"; done
else
  ui_dim "${loaded_secrets[*]}"
fi

# Two different kinds of unconfigured value, reported separately because the
# fix differs: EDIT-ME means "put a real value in .env", set-in-keychain means
# "the Keychain lookup above found nothing".
# || true matters: under set -e, a variable declared in vars.sh but not yet
# a line in an existing deployment's .env (exactly what happens the first
# time a new optional-profile variable is added, before that .env has been
# regenerated) makes grep return no match, which is exit 1, which kills the
# whole script here rather than just leaving that one profile unconfigured.
# Found by adding PORTAL_EDITS/PORTAL_SECRETS to a deployment whose .env
# predated them; scripts/novak's own envval() already had this guard.
envval() { grep -E "^${1}=" "$NOVAK_HOME/.env" 2>/dev/null | head -1 | cut -d= -f2- || true ; }
# A blank <SERVICE>_BIND means NOVAK_BIND, as in docker-compose.yml. Hindsight never follows it.
bindval() {
  local v; v="$(envval "$1")"
  [ -n "$v" ] || v="$(envval NOVAK_BIND)"
  printf '%s' "$v"
}
# The address this host itself uses to reach a published port.
localaddr() {
  local v; v="$(bindval "$1")"
  case "$v" in ""|0.0.0.0) v=127.0.0.1 ;; esac
  printf '%s' "$v"
}

# The console is optional (docs/deploy-checklist.md phase 9 calls it genuinely
# skippable), so its configuration must not gate anything else. Rather than
# demand its values, decide here whether it is configured; if not, it is left
# out and everything else starts. Same rule the reconciler applies to an
# unconfigured MCP server.
console_missing=()
for var in "${CONSOLE_EDITS[@]}"; do
  v="$(envval "$var")"
  case "$v" in ""|EDIT-ME|changeme) console_missing+=("$var") ;; esac
done
for var in "${CONSOLE_SECRETS[@]}"; do
  v="${!var:-$(envval "$var")}"
  case "$v" in ""|set-in-keychain|changeme) console_missing+=("$var") ;; esac
done

portal_missing=()
for var in "${PORTAL_EDITS[@]}"; do
  v="$(envval "$var")"
  case "$v" in ""|EDIT-ME|changeme) portal_missing+=("$var") ;; esac
done
for var in "${PORTAL_SECRETS[@]}"; do
  v="${!var:-$(envval "$var")}"
  case "$v" in ""|set-in-keychain|changeme) portal_missing+=("$var") ;; esac
done

router_missing=()
for var in ${ROUTER_EDITS[@]+"${ROUTER_EDITS[@]}"}; do
  v="$(envval "$var")"
  case "$v" in ""|EDIT-ME|changeme) router_missing+=("$var") ;; esac
done
for var in "${ROUTER_SECRETS[@]}"; do
  v="${!var:-$(envval "$var")}"
  case "$v" in ""|set-in-keychain|changeme) router_missing+=("$var") ;; esac
done

ingest_missing=()
for var in ${INGEST_EDITS[@]+"${INGEST_EDITS[@]}"}; do
  v="$(envval "$var")"
  case "$v" in ""|EDIT-ME|changeme) ingest_missing+=("$var") ;; esac
done
for var in "${INGEST_SECRETS[@]}"; do
  v="${!var:-$(envval "$var")}"
  case "$v" in ""|set-in-keychain|changeme) ingest_missing+=("$var") ;; esac
done

unedited=()
for var in "${REQUIRED_EDITS[@]}"; do
  v="$(envval "$var")"
  case "$v" in ""|EDIT-ME|changeme) unedited+=("$var") ;; esac
done
if [ ${#unedited[@]} -gt 0 ]; then
  echo "" >&2
  ui_err "These need real values in $NOVAK_HOME/.env:"
  for var in "${unedited[@]}"; do ui_cmd "$var"; done
  echo "" >&2
  ui_hint "HOST_NAME is how other machines reach this one (a Tailscale name works"
  ui_hint "well). See the comments in that file — it says which lines to edit and"
  ui_hint "which to leave alone."
  echo "" >&2
  exit 1
fi

# Secrets: these must have resolved from the Keychain. A value still reading
# set-in-keychain means the lookup found nothing — usually because it was added
# under a different account, since the login keychain is per-user.
REQUIRED_SECRETS=("${CORE_SECRETS[@]}")

missing=()
for var in "${REQUIRED_SECRETS[@]}"; do
  v="${!var:-$(envval "$var")}"
  case "$v" in ""|set-in-keychain|changeme) missing+=("$var") ;; esac
done
if [ ${#missing[@]} -gt 0 ]; then
  echo "" >&2
  if [ "$PLATFORM" = "Darwin" ]; then
    ui_err "These secrets were not found in the Keychain:"
    for var in "${missing[@]}"; do
      ui_cmd "security add-generic-password -s \"novak/${var}\" -a $(whoami) -w"
    done
    echo "" >&2
    ui_hint "Run those as $(whoami) — the login keychain is per-user, so items"
    ui_hint "added under another account are invisible here."
  else
    ui_err "These secrets are not set:"
    for var in "${missing[@]}"; do
      ui_cmd "novak secret set ${var}"
    done
  fi
  echo "" >&2
  exit 1
fi

# The reconciler needs PyYAML. Rather than depend on whichever python3 and
# pip3 happen to be first on PATH — they are often different interpreters, and
# `pip --user` is per-account and blocked outright on Homebrew python (PEP 668)
# — keep a small virtualenv in NOVAK_HOME. Self-healing, and immune to the
# system Python being upgraded or replaced underneath it.
VENV="$NOVAK_HOME/.venv"
PY="$VENV/bin/python3"

if [ ! -x "$PY" ] || ! "$PY" -c 'import yaml' 2>/dev/null; then
  SYS_PY=$(command -v python3 || true)
  if [ -z "$SYS_PY" ]; then
    if [ "$PLATFORM" = "Darwin" ]; then
      ui_err "python3 not found. Install Xcode command line tools:"
      ui_cmd "xcode-select --install"
    else
      ui_err "python3 not found. Unraid ships it at /usr/bin/python3 —"
      ui_hint "check PATH, or install a Python plugin via Community Applications."
    fi
    exit 1
  fi
  ui_section "🐍" "Python"
  ui_info "preparing $VENV (one-off)"
  if ! "$SYS_PY" -m venv "$VENV" 2>/dev/null; then
    ui_err "could not create a virtualenv with $SYS_PY"
    ui_hint "Try: $SYS_PY -m ensurepip --upgrade"
    exit 1
  fi
  if ! "$PY" -m pip install --quiet --upgrade pyyaml; then
    ui_err "could not install PyYAML into $VENV"
    ui_hint "If this machine is offline, install it manually:"
    ui_cmd "$PY -m pip install pyyaml"
    exit 1
  fi
  ui_ok "PyYAML ready"
fi
# Compose reads COMPOSE_PROFILES from the environment, and the reconciler is
# what runs `docker compose up`, so this is all it takes to include or omit
# any optional profile — no reconciler change, and nothing here needs to
# know about them beyond this check. Additive (comma-joined) since more
# than one can be active at once.
profiles=()
if [ ${#console_missing[@]} -eq 0 ]; then
  profiles+=(console)
else
  ui_skip_later "console" "not configured: ${console_missing[*]}"
fi
if [ ${#portal_missing[@]} -eq 0 ]; then
  profiles+=(portal)
else
  ui_skip_later "portal" "not configured: ${portal_missing[*]}"
fi
if [ ${#router_missing[@]} -eq 0 ]; then
  profiles+=(router)
else
  ui_skip_later "router" "not configured: ${router_missing[*]}"
fi
# Ollama is the Linux/GPU engine (docker-compose.yml's ollama service), so it
# is part of the stack whenever an engine in registry/engines.yaml actually
# points at this host's Ollama. It stays out when engines point elsewhere
# (oMLX on a Mac, or an Ollama on another machine), which is why it sits
# behind a profile at all. Nothing else started it on Unraid before this:
# Compose Manager did, through its own profiles file.
ollama_wanted="$("$PY" - "$NOVAK_HOME" <<'PYEOF'
import os, re, sys
import yaml
home = sys.argv[1]
env = {}
for line in open(os.path.join(home, ".env")):
    m = re.match(r"([A-Z0-9_]+)=(.*)", line.strip())
    if m:
        env[m.group(1)] = m.group(2)
path = os.path.join(home, "registry", "engines.yaml")
if not os.path.exists(path):
    sys.exit(0)
port = env.get("OLLAMA_PORT", "11434")
local = {"ollama", "host.docker.internal", "localhost", "127.0.0.1", env.get("HOST_NAME", "")}
for engine in (yaml.safe_load(open(path)) or {}).get("engines") or []:
    url = env.get(engine.get("base_url_var", ""), "")
    m = re.match(r"https?://([^:/]+)(?::(\d+))?", url)
    if m and m.group(1) in local and (m.group(1) == "ollama" or (m.group(2) or "80") == port):
        print("yes")
        break
PYEOF
)"
if [ "$ollama_wanted" = "yes" ]; then
  profiles+=(ollama)
fi
# The engine and the agent front end are opt-in (decision #97).
if [ "$(envval LLAMACPP_ENABLED)" = "true" ]; then
  profiles+=(llamacpp)
fi
if [ "$(envval KEYHOLE_ENABLED)" = "true" ]; then
  if [ "$(envval LLAMACPP_ENABLED)" = "true" ]; then
    ui_skip_later "keyhole" "llama.cpp is also enabled: set LLAMACPP_ENABLED=false to use Keyhole"
  else
    profiles+=(keyhole)
  fi
fi
if [ "$(envval MEMORY_PROXY_ENABLED)" = "true" ]; then
  profiles+=(memory-proxy)
fi
if [ "$(envval HERMES_ENABLED)" = "true" ]; then
  profiles+=(hermes)
fi
# Ingest is an extension, so it is opt-in (INGEST_ENABLED=true) as well as
# needing its token; unlike the profiles above, leaving it unset is not an
# unconfigured feature worth warning about.
if [ "$(envval INGEST_ENABLED)" = "true" ]; then
  if [ ${#ingest_missing[@]} -eq 0 ]; then
    profiles+=(ingest)
  else
    ui_skip_later "ingest" "not configured: ${ingest_missing[*]}"
  fi
fi
# The gateway is an extension too: opt-in with GATEWAY_ENABLED=true. It is given
# only the credentials its directory names, in a mode-600 file.
if [ "$(envval GATEWAY_ENABLED)" = "true" ]; then
  profiles+=(gateway)
  NOVAK_HOME="$NOVAK_HOME" "$PY" "$REPO_DIR/reconciler/gateway_env.py" || ui_warn "could not write gateway.env: the gateway will start without credentials"
fi
# An install that only wants part of the stack names those services in .env (decision #94).
NOVAK_SERVICES="$(envval NOVAK_SERVICES | tr ',' ' ')"
export NOVAK_SERVICES
wanted() { [ -z "$NOVAK_SERVICES" ] || [[ " $NOVAK_SERVICES " == *" $1 "* ]]; }

# The models the boot-time warm-up container loads (decision #81). Always written, so the file mount is a file.
_warm_env=(); [ -n "$(envval OLLAMA_WARM_MODELS)" ] && _warm_env=("OLLAMA_WARM_MODELS=$(envval OLLAMA_WARM_MODELS)")
env NOVAK_HOME="$NOVAK_HOME" ${_warm_env[@]+"${_warm_env[@]}"} "$PY" "$REPO_DIR/reconciler/warm.py" --write 2>/dev/null || : > "$NOVAK_HOME/warm-models.txt"
if [ ${#profiles[@]} -gt 0 ]; then
  export COMPOSE_PROFILES
  COMPOSE_PROFILES="$(IFS=,; echo "${profiles[*]}")"
fi

ui_section "🧩" "Optional services"
if [ ${#profiles[@]} -gt 0 ]; then ui_ok "$(ui_c 32 "on:") ${profiles[*]}"; else ui_info "none enabled"; fi
[ -n "$NOVAK_SERVICES" ] && ui_hint "NOVAK_SERVICES is set: only these start: $NOVAK_SERVICES"
if [ ${#ui_skipped_names[@]} -gt 0 ]; then
  for i in "${!ui_skipped_names[@]}"; do ui_skip "${ui_skipped_names[$i]}" "${ui_skipped_why[$i]}"; done
  ui_hint "everything else starts; set those and re-run to add them."
fi

# Bind-mounted code (see lib/rev.sh): a pull that changes it must recreate its service.
export GATEWAY_CODE_REV INGEST_CODE_REV PERSONA_CODE_REV ROUTER_CODE_REV KEYPROXY_CODE_REV MEMPROXY_CODE_REV
GATEWAY_CODE_REV="$(code_rev gateway/novak_gateway gateway/Dockerfile)"
INGEST_CODE_REV="$(code_rev ingest/novak_ingest ingest/Dockerfile)"
PERSONA_CODE_REV="$(code_rev persona/server.py)"
ROUTER_CODE_REV="$(code_rev router)"
KEYPROXY_CODE_REV="$(code_rev keyproxy)"
MEMPROXY_CODE_REV="$(code_rev memproxy keyproxy)"

# llama.cpp and Keyhole each expect the whole GPU, and can share a network name. Compose leaves a service
# whose profile was switched off running, so the one not chosen is stopped here.
_other_engine=()
case " ${profiles[*]-} " in
  *" keyhole "*)
    _n="$(envval LLAMACPP_CONTAINER_NAME)"; _other_engine=("${_n:-novak-llamacpp}") ;;
  *" llamacpp "*)
    _n="$(envval KEYHOLE_CONTAINER_NAME)"; _m="$(envval KEYHOLE_ENGINE_CONTAINER_NAME)"
    _other_engine=("${_n:-novak-accessproxy}" "${_m:-novak-keyhole-engine}") ;;
esac
for _c in ${_other_engine[@]+"${_other_engine[@]}"}; do
  if [ "$(docker inspect -f '{{.State.Running}}' "$_c" 2>/dev/null)" = "true" ]; then
    docker stop "$_c" >/dev/null && ui_ok "stopped $_c: the other engine is selected"
  fi
done

# Open WebUI does not keep tool connections made through its API (OWUI_PERSISTENT_CONFIG=false makes the
# environment authoritative, decision #66), so it is given them in its environment, where they survive any
# restart (decision #88). The preset file is brought up to date first, so they come from the current one.
if ! _sync_out="$(NOVAK_HOME="$NOVAK_HOME" "$PY" "$REPO_DIR/reconciler/registry_sync.py" sync 2>&1)"; then
  ui_warn "the Open WebUI preset file is out of date"
  printf '%s\n' "$_sync_out" | while IFS= read -r _l; do ui_dim "$_l"; done
elif [ -n "$_sync_out" ]; then ui_ok "$_sync_out"; fi
if [ -f "$NOVAK_HOME/registry/openwebui.yaml" ]; then
  NOVAK_HOME="$NOVAK_HOME" "$PY" "$REPO_DIR/reconciler/owui_apply.py" --startup-env "$NOVAK_HOME/owui.env" >/dev/null \
    || ui_warn "could not write owui.env: chats may lose their tools when Open WebUI restarts"
fi

NOVAK_HOME="$NOVAK_HOME" "$PY" "$REPO_DIR/reconciler/reconcile.py"

# oMLX profiles. Deliberately non-fatal: oMLX is a host app this script does not
# manage, and at boot the LaunchAgent may well reach here before it is up.
# Failing the whole stack because an inference server is not ready yet would be
# the same mistake as the console gate. It is a no-op when nothing differs, so
# running it every time costs nothing and never restarts oMLX needlessly.
#
# Only when an engine actually points at oMLX: a deployment on Ollama (Spire)
# has no oMLX to reach, and reporting "cannot reach oMLX" on every run was noise.
omlx_wanted="$("$PY" - "$NOVAK_HOME" <<'PYEOF'
import os, re, sys
import yaml
home = sys.argv[1]
env = {}
for line in open(os.path.join(home, ".env")):
    m = re.match(r"([A-Z0-9_]+)=(.*)", line.strip())
    if m:
        env[m.group(1)] = m.group(2)
port = env.get("OMLX_PORT", "8000")
urls = [env.get("DEFAULT_ENGINE_BASE_URL", "")]
names = []
for path in (os.path.join(home, "registry", "engines.yaml"),):
    if os.path.exists(path):
        for e in (yaml.safe_load(open(path)) or {}).get("engines") or []:
            names.append(e.get("name", ""))
            urls.append(env.get(e.get("base_url_var", ""), ""))
for url in urls:
    m = re.match(r"https?://([^:/]+)(?::(\d+))?", url or "")
    # A bare name is another container (llama.cpp also listens on 8000); oMLX runs on a host.
    host = m.group(1) if m else ""
    is_host = "." in host or host in ("localhost", env.get("HOST_NAME", ""))
    if m and is_host and (m.group(2) or "80") == port:
        print("yes"); break
else:
    if any("omlx" in n.lower() for n in names):
        print("yes")
PYEOF
)"
if [ "$omlx_wanted" = "yes" ] && [ -f "$REPO_DIR/reconciler/omlx_apply.py" ]; then
  ui_section "🧠" "oMLX"
  if ! NOVAK_HOME="$NOVAK_HOME" "$PY" "$REPO_DIR/reconciler/omlx_apply.py"; then
    ui_warn "oMLX profiles not applied: run 'novak omlx apply' once it is up."
  fi
fi

# The tool connections already reached Open WebUI as it started (above). Applying the file through its
# API also sets the model presets, which it keeps in its database, and reaches a container that was not
# recreated.
if [ -f "$NOVAK_HOME/registry/openwebui.yaml" ] && [ -n "${OWUI_ADMIN_API_KEY:-}" ] \
   && [ "$OWUI_ADMIN_API_KEY" != "set-in-keychain" ] && docker ps --format '{{.Names}}' | grep -q 'open-webui'; then
  ui_section "🪟" "Open WebUI"
  _owui_port="$(envval OPENWEBUI_PORT)"; _owui_port="${_owui_port:-13400}"
  for _i in $(seq 1 30); do
    [ "$(curl -s -m 3 -o /dev/null -w '%{http_code}' "http://$(localaddr OPENWEBUI_BIND):${_owui_port}/health" || true)" = "200" ] && break
    sleep 3
  done
  if _owui_out="$(OPENWEBUI_BIND="$(bindval OPENWEBUI_BIND)" OPENWEBUI_PORT="$_owui_port" NOVAK_HOME="$NOVAK_HOME" "$PY" "$REPO_DIR/reconciler/owui_apply.py" --apply 2>&1)"; then
    if printf '%s' "$_owui_out" | grep -q 'matches the file'; then ui_ok "matches registry/openwebui.yaml"
    else ui_ok "re-applied registry/openwebui.yaml"; printf '%s\n' "$_owui_out" | grep -E '^  (add|change)' | while read -r _l; do ui_dim "$_l"; done; fi
  else
    ui_warn "could not apply registry/openwebui.yaml: run 'novak owui drift' to see why"
    printf '%s\n' "$_owui_out" | tail -3 | while read -r _l; do ui_dim "$_l"; done
  fi
fi

# Hermes keeps its settings in its own folder. If a registry/hermes.yaml exists (`novak hermes init` makes one),
# make Hermes match it, safely: copies first, read back, restart only if something changed, undo on failure.
if [ "$(envval HERMES_ENABLED)" = "true" ] && [ -f "$NOVAK_HOME/registry/hermes.yaml" ] \
   && docker ps --format '{{.Names}}' | grep -q 'hermes'; then
  ui_section "🪽" "Hermes"
  if _hermes_out="$(HERMES_DATA_DIR="$(envval HERMES_DATA_DIR)" HERMES_CONTAINER_NAME="$(envval HERMES_CONTAINER_NAME)" \
        NOVAK_HOME="$NOVAK_HOME" "$PY" "$REPO_DIR/reconciler/hermes_apply.py" --apply 2>&1)"; then
    if printf '%s' "$_hermes_out" | grep -q 'matches the file'; then ui_ok "matches registry/hermes.yaml"
    else ui_ok "re-applied registry/hermes.yaml"; printf '%s\n' "$_hermes_out" | grep -E '^  (add|change)' | while read -r _l; do ui_dim "$_l"; done; fi
  else
    ui_warn "could not apply registry/hermes.yaml (Hermes was left as it was): run 'novak hermes drift' to see why"
    printf '%s\n' "$_hermes_out" | tail -4 | while read -r _l; do ui_dim "$_l"; done
  fi
fi

# The clients report (decision #104): what Hermes and Open WebUI have installed, for the console. Read-only, and
# never allowed to fail an update.
mkdir -p "$NOVAK_HOME/status" 2>/dev/null || true
if _clients_out="$(HERMES_ENABLED="$(envval HERMES_ENABLED)" HERMES_CONTAINER_NAME="$(envval HERMES_CONTAINER_NAME)" \
      OWUI_ADMIN_API_KEY="$(secret_get OWUI_ADMIN_API_KEY 2>/dev/null)" OPENWEBUI_BIND="$(bindval OPENWEBUI_BIND)" \
      OPENWEBUI_PORT="$(envval OPENWEBUI_PORT)" NOVAK_HOME="$NOVAK_HOME" \
      "$PY" "$REPO_DIR/reconciler/clients_report.py" 2>&1)"; then
  ui_dim "clients report: ${_clients_out##*/}"
fi

# What the console's Overview page shows about the containers (decision #108). Non-fatal.
"$NOVAK_HOME/.venv/bin/python" "$REPO_DIR/reconciler/overview_report.py" >/dev/null 2>&1 || true

# The helper for the console's approved requests (decision #105). Off unless KONZOL_ACTIONS=true.
mkdir -p "$NOVAK_HOME/outbox" 2>/dev/null || true
if [ "$(envval KONZOL_ACTIONS)" = "true" ]; then
  ui_section "🛎" "Console requests"
  "$REPO_DIR/scripts/novak" actions start 2>&1 | while read -r _l; do ui_dim "$_l"; done
fi

# Warm the resident models now: recreating Ollama (a new image, a changed setting) empties it.
if wanted ollama && printf '%s' "${COMPOSE_PROFILES:-}" | grep -q 'ollama'; then
  ui_section "🔥" "Warm-up"
  if _warm_out="$(env NOVAK_HOME="$NOVAK_HOME" OLLAMA_BIND="$(bindval OLLAMA_BIND)" OLLAMA_PORT="$(envval OLLAMA_PORT)" \
      ${_warm_env[@]+"${_warm_env[@]}"} "$PY" "$REPO_DIR/reconciler/warm.py" 2>&1)"; then
    printf '%s\n' "$_warm_out" | while read -r _l; do ui_dim "$_l"; done
  else
    ui_warn "could not warm the models: run 'novak warm' to see why"
    printf '%s\n' "$_warm_out" | tail -3 | while read -r _l; do ui_dim "$_l"; done
  fi
fi

ui_section "📋" "Status"
_ps="$(docker compose \
  --project-directory "$NOVAK_HOME" \
  --env-file "$NOVAK_HOME/.env" \
  ${_secrets_env_file:+--env-file "$_secrets_env_file"} \
  -f "$REPO_DIR/docker-compose.yml" \
  -f "$NOVAK_HOME/docker-compose.mcp.yml" \
  ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}')"
if ui_color; then
  # header bold; healthy/up green; anything unhealthy, restarting or exited red.
  printf '%s\n' "$_ps" | awk '
    NR == 1 { printf "\033[1m%s\033[0m\n", $0; next }
    /unhealthy|Exited|Restarting|Dead/ { printf "\033[31m✗ %s\033[0m\n", $0; next }
    /healthy|Up/ { printf "\033[32m✓\033[0m %s\n", $0; next }
    { printf "  %s\n", $0 }' | sed 's/^\(\x1b\[1m\)/  \1/'
else
  printf '%s\n' "$_ps"
fi
