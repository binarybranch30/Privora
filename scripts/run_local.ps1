# Start Privora locally: the Policy Sandbox site, both workspaces, the Northstar workload and the dashboard.
# One-time setup:
#   docker compose up -d --wait
#   .\.venv\Scripts\python.exe -m scripts.make_dev_cert certs/policy-site
#   .\.venv\Scripts\python.exe -m scripts.provision_workspace sandbox --fixture-ca <absolute path to certs/policy-site.crt>
#   .\.venv\Scripts\python.exe -m scripts.provision_workspace production --hosts <comma-separated policy hosts>
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$python = Join-Path $root '.venv\Scripts\python.exe'

function Read-Setting($file, $key) { ((Get-Content $file | Where-Object { $_ -match "^$key=" }) -split '=', 2)[1] }

if (-not (Test-Path 'secrets\policy-site.env')) {
    $code = -join ((48..57 + 97..122) | Get-Random -Count 20 | ForEach-Object { [char]$_ })
    "POLICY_SITE_PASSCODE=$code" | Out-File -Encoding ascii 'secrets\policy-site.env'
}
$passcode = Read-Setting 'secrets\policy-site.env' 'POLICY_SITE_PASSCODE'
$commands = @(
    "`$env:POLICY_SITE_PASSCODE='$passcode'; `$env:POLICY_SITE_DB='$root\secrets\policy-site.db'; & '$python' -m uvicorn policy_site.app:app --host 127.0.0.1 --port 8450 --ssl-certfile certs\policy-site.crt --ssl-keyfile certs\policy-site.key",
    "`$env:PRIVORA_LIVE_CONFIG='.env.sandbox'; & '$python' -m uvicorn privora.app:app_factory --factory --host 127.0.0.1 --port 8002",
    "Start-Sleep 6; & '$python' -m privora.workload --url http://127.0.0.1:8002/mcp/ --tokens secrets\sandbox-actors.env"
)
$sessions = "`$env:PRIVORA_SANDBOX_ADMIN_SECRET='$(Read-Setting '.env.sandbox' 'LIVE_ADMIN_SECRET')'; "
if (Test-Path '.env.production') {
    $commands += "`$env:PRIVORA_LIVE_CONFIG='.env.production'; & '$python' -m uvicorn privora.app:app_factory --factory --host 127.0.0.1 --port 8001"
    $sessions += "`$env:PRIVORA_PRODUCTION_ADMIN_SECRET='$(Read-Setting '.env.production' 'LIVE_ADMIN_SECRET')'; "
}
$commands += $sessions + "`$env:NEXT_PUBLIC_PRIVORA_LOCAL_SESSION='1'; `$env:PRIVORA_LOCAL_ORIGIN='http://127.0.0.1:3000'; npm.cmd --prefix frontend run dev -- --hostname 127.0.0.1 --port 3000"

foreach ($command in $commands) { Start-Process powershell -ArgumentList '-NoExit', '-Command', $command -WorkingDirectory $root }
Write-Host "Dashboard:      http://127.0.0.1:3000  (switch workspace in the sidebar)"
Write-Host "Policy Sandbox: https://127.0.0.1:8450  (local certificate; passcode in secrets\policy-site.env)"
