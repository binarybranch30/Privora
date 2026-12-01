#!/usr/bin/env bash
# Privora in one command (macOS and Linux). Sets up whatever is missing, then starts the whole local stack:
# the Policy Sandbox site, the Sandbox and Production instances, the Northstar workload and the dashboard.
#
#   ./start.sh                  set up and start everything (safe to re-run; it restarts the stack)
#   ./start.sh --sandbox-only   skip the Production instance (uses less memory, works offline)
#   ./start.sh --no-browser     don't open the dashboard when ready
#   ./stop.sh                   stop everything
#
# Every step is idempotent: re-running after a `git pull` installs new dependencies and applies new migrations.
# Logs are written to logs/<component>.log. Windows uses start.cmd, which does the same.

set -u
set -m   # each background component gets its own process group, so stopping it stops its children too

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"
LOGS="$ROOT/logs"
PIDS="$LOGS/running.pids"
SANDBOX_ONLY=0
NO_BROWSER=0
STOP=0
for arg in "$@"; do
  case "$arg" in
    --sandbox-only) SANDBOX_ONLY=1 ;;
    --no-browser) NO_BROWSER=1 ;;
    --stop) STOP=1 ;;
    *) echo "Unknown option: $arg (use --sandbox-only, --no-browser or --stop)"; exit 2 ;;
  esac
done

if [ -x "$ROOT/.venv/bin/python" ]; then PY="$ROOT/.venv/bin/python"; else PY="$ROOT/.venv/Scripts/python.exe"; fi

step() { printf '\n\033[36m> %s\033[0m\n' "$1"; }
fail() { printf '\n\033[31m%s\033[0m\n' "$1"; exit 1; }
setting() { grep -E "^$2=" "$1" 2>/dev/null | head -n 1 | cut -d= -f2-; }

listener() {  # PID listening on a local TCP port, if any
  if command -v lsof >/dev/null 2>&1; then lsof -nP -t -iTCP:"$1" -sTCP:LISTEN 2>/dev/null | head -n 1; fi
}

kill_group() {  # stop a component and everything it started
  kill -TERM -- "-$1" 2>/dev/null || kill -TERM "$1" 2>/dev/null
  sleep 1
  kill -KILL -- "-$1" 2>/dev/null || true
}

stop_privora() {
  local count=0 pid command port
  if [ -f "$PIDS" ]; then
    while read -r pid; do
      if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then kill_group "$pid"; count=$((count + 1)); fi
    done < "$PIDS"
    rm -f "$PIDS"
  fi
  # Leftovers from an earlier manual start: only Privora's own processes, never anything else on these ports.
  for port in 8450 8002 8001 3000; do
    pid="$(listener "$port")"
    if [ -n "$pid" ]; then
      command="$(ps -o command= -p "$pid" 2>/dev/null)"
      case "$command" in
        *policy_site.app*|*privora.app*|*next*) kill -TERM "$pid" 2>/dev/null; count=$((count + 1)) ;;
      esac
    fi
  done
  if command -v pkill >/dev/null 2>&1 && pkill -f "privora.workload" 2>/dev/null; then count=$((count + 1)); fi
  echo "$count"
}

if [ "$STOP" = 1 ]; then
  stopped="$(stop_privora)"
  if [ "$stopped" -gt 0 ]; then echo "Stopped Privora ($stopped processes)."; else echo "Privora was not running."; fi
  exit 0
fi

# --- 1. Prerequisites --------------------------------------------------------------------------
step "Checking prerequisites"
missing=""
command -v git >/dev/null 2>&1 || missing="$missing\n  Git: https://git-scm.com/downloads"
command -v docker >/dev/null 2>&1 || missing="$missing\n  Docker Desktop: https://www.docker.com/products/docker-desktop/"
command -v uv >/dev/null 2>&1 || missing="$missing\n  uv: curl -LsSf https://astral.sh/uv/install.sh | sh"
command -v npm >/dev/null 2>&1 || missing="$missing\n  Node.js 24 LTS: https://nodejs.org/"
[ -z "$missing" ] || fail "$(printf "Install these, open a new terminal, then run ./start.sh again:$missing")"
node_major="$(node --version | sed -E 's/^v([0-9]+).*/\1/')"
[ "$node_major" -ge 20 ] || fail "Node.js $node_major is too old; install Node.js 24 LTS from https://nodejs.org/"
docker info >/dev/null 2>&1 || fail 'Docker is installed but not running. Start Docker Desktop, wait until it says "running", then run ./start.sh again.'

previous="$(stop_privora)"
[ "$previous" -gt 0 ] && echo "Stopped the previous run ($previous processes)."
for entry in policy-site:8450 sandbox:8002 production:8001 dashboard:3000; do
  name="${entry%%:*}"; port="${entry##*:}"
  [ "$SANDBOX_ONLY" = 1 ] && [ "$name" = production ] && continue
  pid="$(listener "$port")"
  [ -z "$pid" ] || fail "Port $port (needed for $name) is already used by '$(ps -o comm= -p "$pid" 2>/dev/null)'. Close it and try again."
done

# --- 2. Setup (each step skips or is quick when already done) ----------------------------------
step "Starting the database (Docker)"
docker compose up -d --wait || fail "Starting the database failed. See the output above."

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

step "Preparing workspaces (databases, secrets, migrations)"
"$PY" -m scripts.provision_workspace sandbox --fixture-ca "$CERT" || fail "Provisioning the Sandbox workspace failed."
if [ "$SANDBOX_ONLY" = 0 ]; then
  "$PY" -m scripts.provision_workspace production || fail "Provisioning the Production workspace failed."
fi
PASSCODE_FILE="$ROOT/secrets/policy-site.env"
if [ ! -f "$PASSCODE_FILE" ]; then
  echo "POLICY_SITE_PASSCODE=$(LC_ALL=C tr -dc 'a-z0-9' < /dev/urandom | head -c 20)" > "$PASSCODE_FILE"
fi

# --- 3. Start ----------------------------------------------------------------------------------
mkdir -p "$LOGS"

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

step "Starting Privora"
nohup env POLICY_SITE_PASSCODE="$(setting "$PASSCODE_FILE" POLICY_SITE_PASSCODE)" POLICY_SITE_DB="$ROOT/secrets/policy-site.db" \
  "$PY" -m uvicorn policy_site.app:app --host 127.0.0.1 --port 8450 --ssl-certfile certs/policy-site.crt --ssl-keyfile certs/policy-site.key \
  > "$LOGS/policy-site.log" 2>&1 &
site=$!; echo "$site" >> "$PIDS"
wait_for policy-site "$site" 8450 60

nohup env PRIVORA_LIVE_CONFIG=.env.sandbox "$PY" -m uvicorn privora.app:app_factory --factory --host 127.0.0.1 --port 8002 > "$LOGS/sandbox.log" 2>&1 &
sandbox=$!; echo "$sandbox" >> "$PIDS"
wait_for sandbox "$sandbox" 8002 90
nohup "$PY" -m privora.workload --url http://127.0.0.1:8002/mcp/ --tokens secrets/sandbox-actors.env > "$LOGS/workload.log" 2>&1 &
echo $! >> "$PIDS"

WORKSPACES="production:Production,sandbox:Northstar Sandbox"
PORTS="sandbox=8002,production=8001"
PRODUCTION_SECRET=""
if [ "$SANDBOX_ONLY" = 1 ]; then
  WORKSPACES="sandbox:Northstar Sandbox"; PORTS="sandbox=8002"
else
  nohup env PRIVORA_LIVE_CONFIG=.env.production "$PY" -m uvicorn privora.app:app_factory --factory --host 127.0.0.1 --port 8001 > "$LOGS/production.log" 2>&1 &
  production=$!; echo "$production" >> "$PIDS"
  wait_for production "$production" 8001 90
  PRODUCTION_SECRET="$(setting .env.production LIVE_ADMIN_SECRET)"
fi

nohup env PRIVORA_SANDBOX_ADMIN_SECRET="$(setting .env.sandbox LIVE_ADMIN_SECRET)" PRIVORA_PRODUCTION_ADMIN_SECRET="$PRODUCTION_SECRET" \
  NEXT_PUBLIC_PRIVORA_LOCAL_SESSION=1 PRIVORA_LOCAL_ORIGIN=http://127.0.0.1:3000 \
  NEXT_PUBLIC_PRIVORA_WORKSPACES="$WORKSPACES" PRIVORA_WORKSPACE_PORTS="$PORTS" \
  npm --prefix frontend run dev -- --hostname 127.0.0.1 --port 3000 > "$LOGS/dashboard.log" 2>&1 &
dashboard=$!; echo "$dashboard" >> "$PIDS"
wait_for dashboard "$dashboard" 3000 120
echo "  compiling the dashboard..."
curl -s -o /dev/null --max-time 180 http://127.0.0.1:3000/ || true

printf '\n\033[32mPrivora is running.\033[0m\n'
echo "  Dashboard        http://127.0.0.1:3000"
if [ -n "$PUBLIC_SITE" ]; then
  echo "  Policy Sandbox   $PUBLIC_SITE   (public; the Sandbox reads this site. Passcode: the one set on Render)"
  echo "                   local copy still at https://127.0.0.1:8450, passcode $(setting "$PASSCODE_FILE" POLICY_SITE_PASSCODE)"
else
  echo "  Policy Sandbox   https://127.0.0.1:8450   passcode: $(setting "$PASSCODE_FILE" POLICY_SITE_PASSCODE)"
fi
echo "                   (your browser will warn about the local certificate; continue to the site)"
echo "  Logs             logs/"
echo "  Stop             ./stop.sh"
TOKEN=""
[ "$SANDBOX_ONLY" = 0 ] && TOKEN="$(setting secrets/production-actors.env claude-code)"
if [ -n "$TOKEN" ]; then
  printf '\n\033[36mConnect Claude Code to Production (run once in any terminal):\033[0m\n'
  echo "  claude mcp add --transport http privora http://127.0.0.1:8001/mcp/ --header \"Authorization: Bearer $TOKEN\""
fi
if [ "$NO_BROWSER" = 0 ]; then
  if command -v open >/dev/null 2>&1; then open http://127.0.0.1:3000; elif command -v xdg-open >/dev/null 2>&1; then xdg-open http://127.0.0.1:3000 >/dev/null 2>&1; fi
fi
