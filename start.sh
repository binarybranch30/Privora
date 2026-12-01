#!/usr/bin/env bash
# Privora in one command (macOS and Linux). Sets up whatever is missing, then starts the whole local stack:
# the Policy Sandbox site, the Sandbox and Production instances, the Northstar workload and the dashboard.
#
#   ./start.sh                  set up and start everything (safe to re-run; it restarts the stack)
#   ./start.sh --sandbox-only   skip the Production instance (uses less memory, works offline)
#   ./start.sh --no-browser     don't open the dashboard when ready
#   ./start.sh --no-docker      use a PostgreSQL you already run instead of Docker (see below)
#   ./stop.sh                   stop everything
#
# Without Docker: install PostgreSQL 15 or newer (for example `brew install postgresql@17`), start it, and give
# the launcher a role that may create roles and databases:
#   PRIVORA_DATABASE_ADMIN_URL=postgresql://USER@127.0.0.1:5432/postgres ./start.sh --no-docker
# (default: postgresql://$USER@127.0.0.1:5432/postgres, which is what Homebrew's PostgreSQL creates).
#
# Ports (defaults shown) can be moved, for example to run a second copy next to this one:
#   PRIVORA_DASHBOARD_PORT=3000 PRIVORA_SANDBOX_PORT=8002 PRIVORA_PRODUCTION_PORT=8001 PRIVORA_POLICY_SITE_PORT=8450
# Use the same variables with ./stop.sh.
#
# Demo fallback when the public Policy Sandbox site is unreachable: PRIVORA_POLICY_SITE_LAN=1 also serves the local
# site on this machine's network addresses (for example a phone hotspot), so judges can edit from their phones.
# Privora itself still reads it over 127.0.0.1. Off by default; see docs/DEMO_RUNBOOK.md.
#
# Every step is idempotent: re-running after a `git pull` installs new dependencies and applies new migrations.
# Logs are written to logs/<component>.log. Windows uses start.cmd, which does the same.

set -u
set -m   # each background component gets its own process group, so stopping it stops its children too

ROOT="$(cd "$(dirname "$0")" && pwd -P)"
cd "$ROOT" || exit 1
LOGS="$ROOT/logs"
PIDS="$LOGS/running.pids"
LOCK="$LOGS/.start.lock"
SANDBOX_ONLY=0
NO_BROWSER=0
NO_DOCKER=0
STOP=0
for arg in "$@"; do
  case "$arg" in
    --sandbox-only) SANDBOX_ONLY=1 ;;
    --no-browser) NO_BROWSER=1 ;;
    --no-docker) NO_DOCKER=1 ;;
    --stop) STOP=1 ;;
    *) echo "Unknown option: $arg (use --sandbox-only, --no-browser, --no-docker or --stop)"; exit 2 ;;
  esac
done

step() { printf '\n\033[36m> %s\033[0m\n' "$1"; }
fail() { printf '\n\033[31m%s\033[0m\n' "$1" >&2; exit 1; }
setting() { grep -E "^$2=" "$1" 2>/dev/null | head -n 1 | cut -d= -f2-; }

port_setting() {  # name default: a validated TCP port from the environment
  local value="${!1:-$2}"
  case "$value" in ''|*[!0-9]*) fail "$1 must be a port number, not '$value'." ;; esac
  [ "$value" -ge 1024 ] && [ "$value" -le 65535 ] || fail "$1 must be between 1024 and 65535, not $value."
  printf '%s' "$value"
}
DASHBOARD_PORT="$(port_setting PRIVORA_DASHBOARD_PORT 3000)" || exit 1
SANDBOX_PORT="$(port_setting PRIVORA_SANDBOX_PORT 8002)" || exit 1
PRODUCTION_PORT="$(port_setting PRIVORA_PRODUCTION_PORT 8001)" || exit 1
SITE_PORT="$(port_setting PRIVORA_POLICY_SITE_PORT 8450)" || exit 1
if [ "$(printf '%s\n' "$DASHBOARD_PORT" "$SANDBOX_PORT" "$PRODUCTION_PORT" "$SITE_PORT" | sort -u | wc -l | tr -d ' ')" != 4 ]; then
  fail "The four ports must be different: dashboard $DASHBOARD_PORT, sandbox $SANDBOX_PORT, production $PRODUCTION_PORT, policy site $SITE_PORT."
fi

if [ -x "$ROOT/.venv/bin/python" ]; then PY="$ROOT/.venv/bin/python"; else PY="$ROOT/.venv/Scripts/python.exe"; fi

listener() {  # PID listening on a local TCP port, if any
  if command -v lsof >/dev/null 2>&1; then
    lsof -nP -t -iTCP:"$1" -sTCP:LISTEN 2>/dev/null | head -n 1
  fi
}

port_busy() {  # 0 when something accepts connections on 127.0.0.1:<port> (works without lsof too)
  [ -n "$(listener "$1")" ] && return 0
  local python; python="$(command -v python3 || true)"
  [ -n "$python" ] || return 1
  "$python" -c "import socket,sys; s=socket.socket(); s.settimeout(1); sys.exit(0 if s.connect_ex(('127.0.0.1', int(sys.argv[1])))==0 else 1)" "$1" 2>/dev/null
}

process_dir() {  # working directory of a process (empty when it can't be read)
  if command -v lsof >/dev/null 2>&1; then
    lsof -a -p "$1" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -n 1
  elif [ -e "/proc/$1/cwd" ]; then
    readlink "/proc/$1/cwd" 2>/dev/null
  fi
}

ours() {  # 0 when a process belongs to this checkout: started in this folder, or running its own .venv or frontend
  # Exact matches only: another checkout nested inside this folder (a git worktree) is not ours.
  local dir command
  dir="$(process_dir "$1")"
  case "$dir" in "$ROOT"|"$ROOT/frontend") return 0 ;; esac
  command="$(ps -o command= -p "$1" 2>/dev/null)"
  case "$command" in *"$ROOT/.venv/"*|*"$ROOT/frontend/"*) return 0 ;; esac
  return 1
}

kill_group() {  # stop a component and everything it started
  kill -TERM -- "-$1" 2>/dev/null || kill -TERM "$1" 2>/dev/null
  local waited=0
  while [ $waited -lt 10 ] && kill -0 "$1" 2>/dev/null; do sleep 0.5; waited=$((waited + 1)); done
  kill -KILL -- "-$1" 2>/dev/null || true
}

stop_privora() {
  local count=0 pid command port
  if [ -f "$PIDS" ]; then
    while read -r pid; do
      # A PID from an earlier boot may now belong to something else: only stop it if it is still ours.
      if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && ours "$pid"; then kill_group "$pid"; count=$((count + 1)); fi
    done < "$PIDS"
    rm -f "$PIDS"
  fi
  # Leftovers from an earlier manual start: only this checkout's Privora processes, never anything else
  # on these ports (another copy of Privora on the same ports is reported by the port check instead).
  for port in "$SITE_PORT" "$SANDBOX_PORT" "$PRODUCTION_PORT" "$DASHBOARD_PORT"; do
    pid="$(listener "$port")"
    if [ -n "$pid" ] && ours "$pid"; then
      command="$(ps -o command= -p "$pid" 2>/dev/null)"
      case "$command" in
        *policy_site.app*|*privora.app*|*next*) kill -TERM "$pid" 2>/dev/null; count=$((count + 1)) ;;
      esac
    fi
  done
  if command -v pgrep >/dev/null 2>&1; then
    for pid in $(pgrep -f "privora.workload" 2>/dev/null); do
      if ours "$pid"; then kill -TERM "$pid" 2>/dev/null && count=$((count + 1)); fi
    done
  fi
  echo "$count"
}

if [ "$STOP" = 1 ]; then
  stopped="$(stop_privora)"
  if [ "$stopped" -gt 0 ]; then echo "Stopped Privora ($stopped processes)."; else echo "Privora was not running."; fi
  exit 0
fi

# Two launches at once would race for the same ports and files.
mkdir -p "$LOGS"
if ! mkdir "$LOCK" 2>/dev/null; then
  holder="$(cat "$LOCK/pid" 2>/dev/null)"
  if [ -n "$holder" ] && kill -0 "$holder" 2>/dev/null; then
    fail "Another ./start.sh (process $holder) is still starting Privora from this folder. Wait for it to finish."
  fi
  rm -rf "$LOCK"; mkdir "$LOCK" || fail "Could not create $LOCK."
fi
echo $$ > "$LOCK/pid"
trap 'rm -rf "$LOCK"' EXIT

# --- 1. Prerequisites --------------------------------------------------------------------------
step "Checking prerequisites"
missing=""
command -v git >/dev/null 2>&1 || missing="$missing\n  Git: https://git-scm.com/downloads"
if [ "$NO_DOCKER" = 0 ]; then
  command -v docker >/dev/null 2>&1 || missing="$missing\n  Docker Desktop: https://www.docker.com/products/docker-desktop/
    (or skip Docker: start your own PostgreSQL and run ./start.sh --no-docker; see the top of start.sh)"
fi
command -v uv >/dev/null 2>&1 || missing="$missing\n  uv: curl -LsSf https://astral.sh/uv/install.sh | sh"
command -v npm >/dev/null 2>&1 || missing="$missing\n  Node.js 24 LTS: https://nodejs.org/"
[ -z "$missing" ] || fail "$(printf "Install these, open a new terminal, then run ./start.sh again:$missing")"
node_major="$(node --version | sed -E 's/^v([0-9]+).*/\1/')"
[ "$node_major" -ge 20 ] || fail "Node.js $node_major is too old; install Node.js 24 LTS from https://nodejs.org/"
if [ "$NO_DOCKER" = 0 ]; then
  unset PRIVORA_DATABASE_ADMIN_URL   # the Compose database is used; provisioning goes through docker exec
  docker info >/dev/null 2>&1 || fail 'Docker is installed but not running. Start Docker Desktop, wait until it says "running", then run ./start.sh again.
(Or use a PostgreSQL you already run: ./start.sh --no-docker; see the top of start.sh.)'
else
  export PRIVORA_DATABASE_ADMIN_URL="${PRIVORA_DATABASE_ADMIN_URL:-postgresql://${USER:-postgres}@127.0.0.1:5432/postgres}"
fi

previous="$(stop_privora)"
[ "$previous" -gt 0 ] && echo "Stopped the previous run ($previous processes)."
for entry in "policy-site:$SITE_PORT" "sandbox:$SANDBOX_PORT" "production:$PRODUCTION_PORT" "dashboard:$DASHBOARD_PORT"; do
  name="${entry%%:*}"; port="${entry##*:}"
  [ "$SANDBOX_ONLY" = 1 ] && [ "$name" = production ] && continue
  if port_busy "$port"; then
    pid="$(listener "$port")"
    owner="another program"
    if [ -n "$pid" ]; then
      owner="'$(ps -o comm= -p "$pid" 2>/dev/null)' (process $pid)"
      dir="$(process_dir "$pid")"
      [ -n "$dir" ] && owner="$owner, started in $dir"
    fi
    fail "Port $port (needed for $name) is already used by $owner. Close it, or move Privora with PRIVORA_$(printf '%s' "$name" | tr 'a-z-' 'A-Z_')_PORT, and try again."
  fi
done

# --- 2. Setup (each step skips or is quick when already done) ----------------------------------
if [ "$NO_DOCKER" = 0 ]; then
  step "Starting the database (Docker)"
  docker compose up -d --wait || fail "Starting the database failed. See the output above."
fi

step "Installing Python dependencies"
uv sync --locked --python 3.12 --quiet || fail "uv sync failed. See the output above."
if [ -x "$ROOT/.venv/bin/python" ]; then PY="$ROOT/.venv/bin/python"; fi

if [ ! -f frontend/node_modules/.package-lock.json ] || [ frontend/package-lock.json -nt frontend/node_modules/.package-lock.json ]; then
  step "Installing dashboard dependencies (first run takes a minute)"
  npm ci --prefix frontend --no-audit --no-fund --loglevel=error || fail "npm ci failed. See the output above."
fi

CERT="$ROOT/certs/policy-site.crt"
# Local certificates are valid for 30 days; renew them a few days early.
if [ ! -f "$CERT" ] || [ -n "$(find "$CERT" -mtime +25 2>/dev/null)" ]; then
  step "Creating the local certificate for the Policy Sandbox site"
  "$PY" -m scripts.make_dev_cert certs/policy-site || fail "Creating the certificate failed."
fi

# Public Policy Sandbox site: set POLICY_SITE_URL=https://... in secrets/policy-site.env; remove the line to go back to local.
PUBLIC_SITE="$(setting "$ROOT/secrets/policy-site.env" POLICY_SITE_URL)"
if [ -n "$PUBLIC_SITE" ]; then export PRIVORA_POLICY_SITE="$PUBLIC_SITE"; else unset PRIVORA_POLICY_SITE; fi

SANDBOX_REGISTRY="workspaces/sandbox.toml"
if [ "$SITE_PORT" != 8450 ]; then
  # The registry names the local site's port; a copy with the moved port is generated (git-ignored).
  mkdir -p secrets
  "$PY" -m scripts.local_registry workspaces/sandbox.toml secrets/sandbox.local.toml --policy-port "$SITE_PORT" >/dev/null \
    || fail "Writing the Sandbox registry for port $SITE_PORT failed."
  SANDBOX_REGISTRY="secrets/sandbox.local.toml"
fi

if [ "$NO_DOCKER" = 1 ]; then step "Preparing workspaces in your PostgreSQL (databases, secrets, migrations)"
else step "Preparing workspaces (databases, secrets, migrations)"; fi
"$PY" -m scripts.provision_workspace sandbox --registry "$SANDBOX_REGISTRY" --fixture-ca "$CERT" \
  || fail "Provisioning the Sandbox workspace failed."
if [ "$SANDBOX_ONLY" = 0 ]; then
  "$PY" -m scripts.provision_workspace production || fail "Provisioning the Production workspace failed."
fi
PASSCODE_FILE="$ROOT/secrets/policy-site.env"
if [ ! -f "$PASSCODE_FILE" ]; then
  echo "POLICY_SITE_PASSCODE=$(LC_ALL=C tr -dc 'a-z0-9' < /dev/urandom | head -c 20)" > "$PASSCODE_FILE"
fi

# --- 3. Start ----------------------------------------------------------------------------------
wait_for() {  # name pid port seconds
  local deadline=$((SECONDS + $4))
  while [ $SECONDS -lt $deadline ] && kill -0 "$2" 2>/dev/null; do
    if "$PY" -c "import socket,sys; socket.create_connection(('127.0.0.1', int(sys.argv[1])), 1).close()" "$3" 2>/dev/null; then
      printf '  \033[32m%s is up on port %s\033[0m\n' "$1" "$3"; return 0
    fi
    sleep 0.5
  done
  printf '\n\033[31m%s did not start. Last lines of logs/%s.log:\033[0m\n' "$1" "$1"
  tail -n 25 "$LOGS/$1.log" 2>/dev/null
  stop_privora > /dev/null
  exit 1
}

SITE_HOST=127.0.0.1
LAN_URLS=""
if [ "${PRIVORA_POLICY_SITE_LAN:-0}" = 1 ]; then
  SITE_HOST=0.0.0.0
  if command -v ifconfig >/dev/null 2>&1; then
    LAN_URLS="$(ifconfig 2>/dev/null | awk '/inet / && $2 != "127.0.0.1" {print $2}' | sed "s#.*#https://&:$SITE_PORT#")"
  elif command -v hostname >/dev/null 2>&1; then
    LAN_URLS="$(hostname -I 2>/dev/null | tr ' ' '\n' | grep -E '^[0-9.]+$' | sed "s#.*#https://&:$SITE_PORT#")"
  fi
fi

step "Starting Privora"
nohup env POLICY_SITE_PASSCODE="$(setting "$PASSCODE_FILE" POLICY_SITE_PASSCODE)" POLICY_SITE_DB="$ROOT/secrets/policy-site.db" \
  "$PY" -m uvicorn policy_site.app:app --host "$SITE_HOST" --port "$SITE_PORT" --ssl-certfile certs/policy-site.crt --ssl-keyfile certs/policy-site.key \
  > "$LOGS/policy-site.log" 2>&1 &
site=$!; echo "$site" >> "$PIDS"
wait_for policy-site "$site" "$SITE_PORT" 60

nohup env PRIVORA_LIVE_CONFIG=.env.sandbox "$PY" -m uvicorn privora.app:app_factory --factory --host 127.0.0.1 --port "$SANDBOX_PORT" > "$LOGS/sandbox.log" 2>&1 &
sandbox=$!; echo "$sandbox" >> "$PIDS"
wait_for sandbox "$sandbox" "$SANDBOX_PORT" 90
nohup "$PY" -m privora.workload --url "http://127.0.0.1:$SANDBOX_PORT/mcp/" --tokens secrets/sandbox-actors.env > "$LOGS/workload.log" 2>&1 &
echo $! >> "$PIDS"

WORKSPACES="production:Production,sandbox:Northstar Sandbox"
PORTS="sandbox=$SANDBOX_PORT,production=$PRODUCTION_PORT"
PRODUCTION_SECRET=""
if [ "$SANDBOX_ONLY" = 1 ]; then
  WORKSPACES="sandbox:Northstar Sandbox"; PORTS="sandbox=$SANDBOX_PORT"
else
  nohup env PRIVORA_LIVE_CONFIG=.env.production "$PY" -m uvicorn privora.app:app_factory --factory --host 127.0.0.1 --port "$PRODUCTION_PORT" > "$LOGS/production.log" 2>&1 &
  production=$!; echo "$production" >> "$PIDS"
  wait_for production "$production" "$PRODUCTION_PORT" 90
  PRODUCTION_SECRET="$(setting .env.production LIVE_ADMIN_SECRET)"
fi

DASHBOARD="http://127.0.0.1:$DASHBOARD_PORT"
nohup env PRIVORA_SANDBOX_ADMIN_SECRET="$(setting .env.sandbox LIVE_ADMIN_SECRET)" PRIVORA_PRODUCTION_ADMIN_SECRET="$PRODUCTION_SECRET" \
  NEXT_PUBLIC_PRIVORA_LOCAL_SESSION=1 PRIVORA_LOCAL_ORIGIN="$DASHBOARD" \
  NEXT_PUBLIC_PRIVORA_WORKSPACES="$WORKSPACES" PRIVORA_WORKSPACE_PORTS="$PORTS" \
  npm --prefix frontend run dev -- --hostname 127.0.0.1 --port "$DASHBOARD_PORT" > "$LOGS/dashboard.log" 2>&1 &
dashboard=$!; echo "$dashboard" >> "$PIDS"
wait_for dashboard "$dashboard" "$DASHBOARD_PORT" 120
echo "  compiling the dashboard..."
curl -s -o /dev/null --max-time 180 "$DASHBOARD/" || true

printf '\n\033[32mPrivora is running.\033[0m\n'
echo "  Dashboard        $DASHBOARD"
if [ -n "$PUBLIC_SITE" ]; then
  echo "  Policy Sandbox   $PUBLIC_SITE   (public; the Sandbox reads this site. Passcode: the one set on Render)"
  echo "                   local copy still at https://127.0.0.1:$SITE_PORT, passcode $(setting "$PASSCODE_FILE" POLICY_SITE_PASSCODE)"
else
  echo "  Policy Sandbox   https://127.0.0.1:$SITE_PORT   passcode: $(setting "$PASSCODE_FILE" POLICY_SITE_PASSCODE)"
fi
echo "                   (your browser will warn about the local certificate; continue to the site)"
if [ "$SITE_HOST" = 0.0.0.0 ]; then
  echo "  On this network  (PRIVORA_POLICY_SITE_LAN=1: phones on the same Wi-Fi or hotspot can edit the local site)"
  if [ -n "$LAN_URLS" ]; then printf '                   %s\n' $LAN_URLS; else echo "                   https://<this computer's address>:$SITE_PORT"; fi
  if [ -n "$PUBLIC_SITE" ]; then
    echo "                   Note: the Sandbox reads $PUBLIC_SITE, not this copy. Comment out POLICY_SITE_URL to switch."
  fi
fi
echo "  Logs             logs/"
echo "  Stop             ./stop.sh"
TOKEN=""
[ "$SANDBOX_ONLY" = 0 ] && TOKEN="$(setting secrets/production-actors.env claude-code)"
if [ -n "$TOKEN" ]; then
  printf '\n\033[36mConnect Claude Code to Production (run once in any terminal):\033[0m\n'
  echo "  claude mcp add --transport http privora http://127.0.0.1:$PRODUCTION_PORT/mcp/ --header \"Authorization: Bearer $TOKEN\""
fi
if [ "$NO_BROWSER" = 0 ]; then
  if command -v open >/dev/null 2>&1; then open "$DASHBOARD"; elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$DASHBOARD" >/dev/null 2>&1; fi
fi
