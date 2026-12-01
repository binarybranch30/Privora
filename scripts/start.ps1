<#
Privora in one command. Sets up whatever is missing, then starts the whole local stack:
the Policy Sandbox site, the Sandbox and Production instances, the Northstar workload and the dashboard.

    .\start.cmd                  set up and start everything (safe to re-run; it restarts the stack)
    .\start.cmd -SandboxOnly     skip the Production instance (uses less memory, works offline)
    .\start.cmd -NoBrowser       don't open the dashboard when ready
    .\start.cmd -NoDocker        use a PostgreSQL you already run instead of Docker (see below)
    .\stop.cmd                   stop everything

Without Docker: install PostgreSQL 15 or newer, start it, and give the launcher a role that may create roles
and databases, for example:
    $env:PRIVORA_DATABASE_ADMIN_URL = 'postgresql://postgres:PASSWORD@127.0.0.1:5432/postgres'; .\start.cmd -NoDocker

Ports (defaults shown) can be moved with environment variables, for example to run a second copy:
    PRIVORA_DASHBOARD_PORT=3000 PRIVORA_SANDBOX_PORT=8002 PRIVORA_PRODUCTION_PORT=8001 PRIVORA_POLICY_SITE_PORT=8450
Use the same variables with .\stop.cmd.

Demo fallback when the public Policy Sandbox site is unreachable: $env:PRIVORA_POLICY_SITE_LAN = '1' also serves the
local site on this computer's network addresses (for example a phone hotspot), so judges can edit from their phones.
Privora itself still reads it over 127.0.0.1. Off by default; see docs\DEMO_RUNBOOK.md.

Every step is idempotent: re-running after a `git pull` installs new dependencies and applies new migrations.
Logs are written to logs\<component>.log.
#>
param([switch]$SandboxOnly, [switch]$NoBrowser, [switch]$NoDocker, [switch]$Stop)

$ErrorActionPreference = 'Continue'
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$python = Join-Path $root '.venv\Scripts\python.exe'
$logs = Join-Path $root 'logs'
$pidFile = Join-Path $logs 'running.pids'
function Write-Step($text) { Write-Host "`n> $text" -ForegroundColor Cyan }
function Stop-WithError($text) { Write-Host "`n$text" -ForegroundColor Red; exit 1 }

function Get-PortSetting($name, $default) {
    $value = [Environment]::GetEnvironmentVariable($name)
    if (-not $value) { return $default }
    $number = 0
    if (-not [int]::TryParse($value, [ref]$number) -or $number -lt 1024 -or $number -gt 65535) {
        Stop-WithError "$name must be a port number between 1024 and 65535, not '$value'."
    }
    return $number
}
$ports = [ordered]@{
    'policy-site' = (Get-PortSetting 'PRIVORA_POLICY_SITE_PORT' 8450)
    'sandbox'     = (Get-PortSetting 'PRIVORA_SANDBOX_PORT' 8002)
    'production'  = (Get-PortSetting 'PRIVORA_PRODUCTION_PORT' 8001)
    'dashboard'   = (Get-PortSetting 'PRIVORA_DASHBOARD_PORT' 3000)
}
if (@($ports.Values | Select-Object -Unique).Count -ne 4) {
    Stop-WithError "The four ports must be different: $(($ports.GetEnumerator() | ForEach-Object { "$($_.Key) $($_.Value)" }) -join ', ')."
}
$sitePort = $ports['policy-site']; $sandboxPort = $ports['sandbox']; $productionPort = $ports['production']; $dashboardPort = $ports['dashboard']
function Assert-Ok($what) { if ($LASTEXITCODE) { Stop-WithError "$what failed (exit code $LASTEXITCODE). See the output above." } }
function Read-Setting($file, $key) { ((Get-Content $file | Where-Object { $_ -match "^$key=" }) -split '=', 2)[1] }
function Stop-Tree($id) { cmd.exe /c "taskkill /T /F /PID $id >nul 2>&1" }

# A process belongs to this checkout when its command line runs this folder's .venv or frontend. Exact folder
# matches only: another copy of Privora (another clone or a git worktree inside this folder) is never stopped.
$ownPaths = @((Join-Path $root '.venv\'), (Join-Path $root 'frontend\'))
function Test-Ours($process) {
    if (-not $process -or -not $process.CommandLine) { return $false }
    foreach ($path in $ownPaths) {
        if ($process.CommandLine.IndexOf($path, [StringComparison]::OrdinalIgnoreCase) -ge 0) { return $true }
    }
    return $false
}

function Stop-Privora {
    $count = 0
    if (Test-Path $pidFile) {
        foreach ($id in Get-Content $pidFile) {
            # Each recorded PID is the cmd.exe wrapper this script started. After a reboot the number may belong
            # to another program, so only a cmd.exe whose command line names this folder's log files is stopped.
            $process = if ($id -match '^\d+$') { Get-CimInstance Win32_Process -Filter "ProcessId=$id" -ErrorAction SilentlyContinue }
            if ($process -and $process.Name -eq 'cmd.exe' -and $process.CommandLine -and
                $process.CommandLine.IndexOf($logs, [StringComparison]::OrdinalIgnoreCase) -ge 0) { Stop-Tree $id; $count++ }
        }
        Remove-Item $pidFile -Force
    }
    # Leftovers from an earlier manual start: only this checkout's Privora processes, never anything else on these ports.
    foreach ($port in $ports.Values) {
        $owners = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess -Unique
        foreach ($owner in $owners) {
            $process = Get-CimInstance Win32_Process -Filter "ProcessId=$owner" -ErrorAction SilentlyContinue
            if ((Test-Ours $process) -and $process.CommandLine -match 'policy_site\.app|privora\.app|next') { Stop-Tree $owner; $count++ }
        }
    }
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -match 'privora\.workload' -and (Test-Ours $_) } | ForEach-Object { Stop-Tree $_.ProcessId; $count++ }
    return $count
}

if ($Stop) {
    $count = Stop-Privora
    if ($count) { Write-Host "Stopped Privora ($count processes)." } else { Write-Host 'Privora was not running.' }
    exit 0
}

# --- 1. Prerequisites --------------------------------------------------------------------------
Write-Step 'Checking prerequisites'
$missing = @{
    'git'     = 'Git: https://git-scm.com/download/win'
    'uv'      = 'uv: powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"'
    'npm.cmd' = 'Node.js 24 LTS: https://nodejs.org/'
}
if (-not $NoDocker) {
    $missing['docker'] = "Docker Desktop: https://www.docker.com/products/docker-desktop/`n    (or skip Docker: start your own PostgreSQL and run .\start.cmd -NoDocker; see the top of scripts\start.ps1)"
}
$absent = @($missing.Keys | Where-Object { -not (Get-Command $_ -ErrorAction SilentlyContinue) })
if ($absent) { Stop-WithError ("Install these, open a new terminal, then run .\start.cmd again:`n  " + (($absent | ForEach-Object { $missing[$_] }) -join "`n  ")) }
$nodeMajor = [int]((node --version) -replace '^v(\d+).*', '$1')
if ($nodeMajor -lt 20) { Stop-WithError "Node.js $nodeMajor is too old; install Node.js 24 LTS from https://nodejs.org/" }
if ($NoDocker) {
    if (-not $env:PRIVORA_DATABASE_ADMIN_URL) {
        Stop-WithError "-NoDocker needs PRIVORA_DATABASE_ADMIN_URL, for example:`n  `$env:PRIVORA_DATABASE_ADMIN_URL = 'postgresql://postgres:PASSWORD@127.0.0.1:5432/postgres'"
    }
} else {
    # The Compose database is used; a direct admin URL from the environment would point provisioning elsewhere.
    Remove-Item env:PRIVORA_DATABASE_ADMIN_URL -ErrorAction SilentlyContinue
    cmd.exe /c 'docker info >nul 2>&1'
    if ($LASTEXITCODE) { Stop-WithError "Docker is installed but not running. Start Docker Desktop, wait until it says `"running`", then run .\start.cmd again.`n(Or use a PostgreSQL you already run: .\start.cmd -NoDocker; see the top of scripts\start.ps1.)" }
}

$previous = Stop-Privora
if ($previous) { Write-Host "Stopped the previous run ($previous processes)." }
foreach ($name in $ports.Keys) {
    if ($SandboxOnly -and $name -eq 'production') { continue }
    $busy = Get-NetTCPConnection -LocalPort $ports[$name] -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($busy) {
        $process = Get-CimInstance Win32_Process -Filter "ProcessId=$($busy.OwningProcess)" -ErrorAction SilentlyContinue
        $owner = if ($process) { "'$($process.Name)' (process $($busy.OwningProcess))" } else { "process $($busy.OwningProcess)" }
        if ($process -and $process.CommandLine -match 'policy_site\.app|privora\.app|next') { $owner += ', which looks like Privora started from another folder' }
        $variable = 'PRIVORA_' + ($name.ToUpper() -replace '-', '_') + '_PORT'
        Stop-WithError "Port $($ports[$name]) (needed for $name) is already used by $owner. Close it, or move Privora with $variable, and try again."
    }
}

# --- 2. Setup (each step skips or is quick when already done) ----------------------------------
if (-not $NoDocker) {
    Write-Step 'Starting the database (Docker)'
    docker compose up -d --wait
    Assert-Ok 'Starting the database'
}

Write-Step 'Installing Python dependencies'
uv sync --locked --python 3.12 --quiet
Assert-Ok 'uv sync'

$installed = Join-Path $root 'frontend\node_modules\.package-lock.json'
if (-not (Test-Path $installed) -or (Get-Item 'frontend\package-lock.json').LastWriteTime -gt (Get-Item $installed).LastWriteTime) {
    Write-Step 'Installing dashboard dependencies (first run takes a minute)'
    npm.cmd ci --prefix frontend --no-audit --no-fund --loglevel=error
    Assert-Ok 'npm ci'
}

$cert = Join-Path $root 'certs\policy-site.crt'
$renew = -not (Test-Path $cert)
if (-not $renew) {
    $renew = (New-Object Security.Cryptography.X509Certificates.X509Certificate2 $cert).NotAfter -lt (Get-Date).AddDays(2)
}
if ($renew) {
    Write-Step 'Creating the local certificate for the Policy Sandbox site'
    & $python -m scripts.make_dev_cert certs/policy-site
    Assert-Ok 'Creating the certificate'
}

# Public Policy Sandbox site: set POLICY_SITE_URL=https://... in secrets\policy-site.env; remove the line to go back to local.
$publicSite = if (Test-Path (Join-Path $root 'secrets\policy-site.env')) { Read-Setting (Join-Path $root 'secrets\policy-site.env') 'POLICY_SITE_URL' }
if ($publicSite) { $env:PRIVORA_POLICY_SITE = $publicSite } else { Remove-Item env:PRIVORA_POLICY_SITE -ErrorAction SilentlyContinue }

$sandboxRegistry = 'workspaces/sandbox.toml'
if ($sitePort -ne 8450) {
    # The registry names the local site's port; a copy with the moved port is generated (git-ignored).
    New-Item -ItemType Directory -Force (Join-Path $root 'secrets') | Out-Null
    & $python -m scripts.local_registry workspaces/sandbox.toml secrets/sandbox.local.toml --policy-port $sitePort | Out-Null
    Assert-Ok "Writing the Sandbox registry for port $sitePort"
    $sandboxRegistry = 'secrets/sandbox.local.toml'
}

Write-Step 'Preparing workspaces (databases, secrets, migrations)'
# With -NoDocker, provisioning connects to PRIVORA_DATABASE_ADMIN_URL directly instead of using docker exec.
& $python -m scripts.provision_workspace sandbox --registry $sandboxRegistry --fixture-ca $cert
Assert-Ok 'Provisioning the Sandbox workspace'
if (-not $SandboxOnly) {
    & $python -m scripts.provision_workspace production
    Assert-Ok 'Provisioning the Production workspace'
}
$passcodeFile = Join-Path $root 'secrets\policy-site.env'
if (-not (Test-Path $passcodeFile)) {
    $code = -join ((48..57 + 97..122) | Get-Random -Count 20 | ForEach-Object { [char]$_ })
    "POLICY_SITE_PASSCODE=$code" | Out-File -Encoding ascii $passcodeFile
}

# --- 3. Start ----------------------------------------------------------------------------------
New-Item -ItemType Directory -Force $logs | Out-Null

function Start-Component($name, $file, $arguments, $environment) {
    # Run through cmd so output goes to a log file without the child inheriting this console's handles:
    # the stack keeps running after this script exits, and piping this script's output never hangs.
    $log = Join-Path $logs "$name.log"
    foreach ($key in $environment.Keys) { Set-Item "env:$key" $environment[$key] }
    $process = Start-Process -FilePath 'cmd.exe' -ArgumentList "/d /s /c `"`"$file`" $arguments > `"$log`" 2>&1`"" `
        -WorkingDirectory $root -WindowStyle Hidden -PassThru
    foreach ($key in $environment.Keys) { Remove-Item "env:$key" }
    Add-Content $pidFile $process.Id
    return $process
}

function Wait-Component($name, $process, $port, $seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline -and -not $process.HasExited) {
        $client = New-Object Net.Sockets.TcpClient
        try { $client.Connect('127.0.0.1', $port); Write-Host "  $name is up on port $port" -ForegroundColor Green; return }
        catch { Start-Sleep -Milliseconds 500 }
        finally { $client.Close() }
    }
    Write-Host "`n$name did not start. Last lines of logs\$name.log:" -ForegroundColor Red
    Get-Content (Join-Path $logs "$name.log") -Tail 25 -ErrorAction SilentlyContinue
    Stop-Privora | Out-Null
    exit 1
}

$siteHost = if ($env:PRIVORA_POLICY_SITE_LAN -eq '1') { '0.0.0.0' } else { '127.0.0.1' }
Write-Step 'Starting Privora'
$site = Start-Component 'policy-site' $python "-m uvicorn policy_site.app:app --host $siteHost --port $sitePort --ssl-certfile certs\policy-site.crt --ssl-keyfile certs\policy-site.key" @{
    POLICY_SITE_PASSCODE = (Read-Setting $passcodeFile 'POLICY_SITE_PASSCODE'); POLICY_SITE_DB = (Join-Path $root 'secrets\policy-site.db') }
Wait-Component 'policy-site' $site $sitePort 60

$sandbox = Start-Component 'sandbox' $python "-m uvicorn privora.app:app_factory --factory --host 127.0.0.1 --port $sandboxPort" @{ PRIVORA_LIVE_CONFIG = '.env.sandbox' }
Wait-Component 'sandbox' $sandbox $sandboxPort 90
Start-Component 'workload' $python "-m privora.workload --url http://127.0.0.1:$sandboxPort/mcp/ --tokens secrets\sandbox-actors.env" @{} | Out-Null

$dashboard = @{
    PRIVORA_SANDBOX_ADMIN_SECRET      = (Read-Setting '.env.sandbox' 'LIVE_ADMIN_SECRET')
    NEXT_PUBLIC_PRIVORA_LOCAL_SESSION = '1'
    PRIVORA_LOCAL_ORIGIN              = "http://127.0.0.1:$dashboardPort"
}
if ($SandboxOnly) {
    $dashboard.NEXT_PUBLIC_PRIVORA_WORKSPACES = 'sandbox:Northstar Sandbox'
    $dashboard.PRIVORA_WORKSPACE_PORTS = "sandbox=$sandboxPort"
} else {
    $dashboard.PRIVORA_WORKSPACE_PORTS = "sandbox=$sandboxPort,production=$productionPort"
    $production = Start-Component 'production' $python "-m uvicorn privora.app:app_factory --factory --host 127.0.0.1 --port $productionPort" @{ PRIVORA_LIVE_CONFIG = '.env.production' }
    Wait-Component 'production' $production $productionPort 90
    $dashboard.PRIVORA_PRODUCTION_ADMIN_SECRET = (Read-Setting '.env.production' 'LIVE_ADMIN_SECRET')
}
$dashboardUrl = "http://127.0.0.1:$dashboardPort"
$frontend = Start-Component 'dashboard' (Get-Command npm.cmd).Source "--prefix frontend run dev -- --hostname 127.0.0.1 --port $dashboardPort" $dashboard
Wait-Component 'dashboard' $frontend $dashboardPort 120
Write-Host '  compiling the dashboard...'
try { Invoke-WebRequest "$dashboardUrl/" -UseBasicParsing -TimeoutSec 180 | Out-Null } catch { }

Write-Host ''
Write-Host 'Privora is running.' -ForegroundColor Green
Write-Host "  Dashboard        $dashboardUrl"
if ($publicSite) {
    Write-Host "  Policy Sandbox   $publicSite   (public; the Sandbox reads this site. Passcode: the one set on Render)"
    Write-Host "                   local copy still at https://127.0.0.1:$sitePort, passcode $(Read-Setting $passcodeFile 'POLICY_SITE_PASSCODE')"
} else {
    Write-Host "  Policy Sandbox   https://127.0.0.1:$sitePort   passcode: $(Read-Setting $passcodeFile 'POLICY_SITE_PASSCODE')"
}
Write-Host '                   (your browser will warn about the local certificate; continue to the site)'
if ($siteHost -eq '0.0.0.0') {
    Write-Host '  On this network  (PRIVORA_POLICY_SITE_LAN=1: phones on the same Wi-Fi or hotspot can edit the local site)'
    Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -ne '127.0.0.1' -and $_.IPAddress -notlike '169.254.*' } |
        ForEach-Object { Write-Host "                   https://$($_.IPAddress):$sitePort" }
    if ($publicSite) { Write-Host "                   Note: the Sandbox reads $publicSite, not this copy. Comment out POLICY_SITE_URL to switch." }
}
Write-Host "  Logs             logs\"
Write-Host "  Stop             .\stop.cmd"
$agentToken = if (-not $SandboxOnly -and (Test-Path 'secrets\production-actors.env')) { Read-Setting 'secrets\production-actors.env' 'claude-code' }
if ($agentToken) {
    Write-Host ''
    Write-Host 'Connect Claude Code to Production (run once in any terminal):' -ForegroundColor Cyan
    Write-Host "  claude mcp add --transport http privora http://127.0.0.1:$productionPort/mcp/ --header `"Authorization: Bearer $agentToken`""
}
if (-not $NoBrowser) { Start-Process $dashboardUrl }
