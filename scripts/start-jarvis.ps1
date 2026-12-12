# Start Jarvis as a desktop app: the core runs hidden and opens the HUD in an
# Edge app window. If Jarvis is already running, this just brings the HUD up.
# Logs: Documents\Jarvis\logs\core.log

$ErrorActionPreference = "Stop"
$core = Join-Path $PSScriptRoot "..\core" | Resolve-Path
$health = "http://127.0.0.1:8765/health"

try {
    Invoke-RestMethod $health -TimeoutSec 2 | Out-Null
    Invoke-RestMethod "http://127.0.0.1:8765/summon" -Method Post -TimeoutSec 5 | Out-Null
    exit 0
} catch {
    # Not running yet: start it below.
}

$uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
if (-not $uv) {
    $uv = Join-Path $env:USERPROFILE ".local\bin\uv.exe"
}
Start-Process -FilePath $uv -ArgumentList "run", "python", "-m", "jarvis", "--window" `
    -WorkingDirectory $core -WindowStyle Hidden
