# Update Jarvis from GitHub (main), then rebuild only what changed.
#
#   powershell -ExecutionPolicy Bypass -File scripts\update-jarvis.ps1            # update now; restarts Jarvis if it was running
#   powershell -ExecutionPolicy Bypass -File scripts\update-jarvis.ps1 -NoRestart # used by start-jarvis.ps1 before it starts
#
# Safe by design: it only fast-forwards. It skips (and says why in
# Documents\Jarvis\logs\update.log) when you're not on main, when tracked files
# have local changes, when your branch has commits GitHub doesn't, or when offline.
# Nothing local is ever discarded.

param([switch]$NoRestart)

# git writes progress to stderr; don't let a caller's "Stop" preference turn that into a failure.
$ErrorActionPreference = "Continue"

$repo = Join-Path $PSScriptRoot ".." | Resolve-Path
# Same folder as the core (jarvis/config.py data_dir), not the OneDrive "Documents".
$dataDir = if ($env:JARVIS_DATA_DIR) { $env:JARVIS_DATA_DIR } else { Join-Path $env:USERPROFILE "Documents\Jarvis" }
$logDir = Join-Path $dataDir "logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir "update.log"

function Write-Log([string]$msg) {
    $line = "{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $msg
    Add-Content -Path $log -Value $line -Encoding utf8
    Write-Output $msg
}

function Invoke-Git {
    $out = & git -C $repo @args 2>&1
    if ($LASTEXITCODE -ne 0) { throw "git $($args -join ' ') failed: $out" }
    return $out
}

try {
    $branch = (Invoke-Git rev-parse --abbrev-ref HEAD) -join ""
    if ($branch -ne "main") { Write-Log "Skipped: on branch '$branch', not main."; exit 0 }

    $dirty = Invoke-Git status --porcelain --untracked-files=no
    if ($dirty) { Write-Log "Skipped: tracked files have local changes (commit or stash them first)."; exit 0 }

    try {
        Invoke-Git fetch --quiet origin main | Out-Null
    } catch {
        Write-Log "Skipped: couldn't reach GitHub ($($_.Exception.Message.Split([Environment]::NewLine)[0]))."
        exit 0
    }

    $old = (Invoke-Git rev-parse HEAD) -join ""
    $new = (Invoke-Git rev-parse origin/main) -join ""
    if ($old -eq $new) { Write-Log "Up to date ($($old.Substring(0, 7)))."; exit 0 }

    & git -C $repo merge-base --is-ancestor HEAD origin/main
    if ($LASTEXITCODE -ne 0) { Write-Log "Skipped: this copy has commits GitHub doesn't have; push or merge them first."; exit 0 }

    $wasRunning = $false
    try { Invoke-RestMethod "http://127.0.0.1:8765/health" -TimeoutSec 2 | Out-Null; $wasRunning = $true } catch { }

    Invoke-Git pull --ff-only --quiet origin main | Out-Null
    $changed = Invoke-Git diff --name-only $old $new
    Write-Log "Updated $($old.Substring(0, 7)) -> $($new.Substring(0, 7)) ($(@($changed).Count) files)."

    if ($changed -match '^core/(pyproject\.toml|uv\.lock)$') {
        Write-Log "Python dependencies changed: uv sync"
        Push-Location (Join-Path $repo "core"); & uv sync --quiet; $code = $LASTEXITCODE; Pop-Location
        if ($code -ne 0) { Write-Log "uv sync failed (exit $code)." }
    }

    $hud = Join-Path $repo "hud"
    $hudChanged = [bool]($changed -match '^hud/')
    if ($changed -match '^hud/package(-lock)?\.json$' -or -not (Test-Path (Join-Path $hud "node_modules"))) {
        Write-Log "HUD dependencies changed: npm ci"
        Push-Location $hud; & npm ci --silent; $code = $LASTEXITCODE; Pop-Location
        if ($code -ne 0) { Write-Log "npm ci failed (exit $code)." }
    }
    if ($hudChanged -or -not (Test-Path (Join-Path $hud "dist\index.html"))) {
        Write-Log "HUD changed: npm run build"
        Push-Location $hud; & npm run build --silent | Out-Null; $code = $LASTEXITCODE; Pop-Location
        if ($code -ne 0) { Write-Log "HUD build failed (exit $code)." }
    }

    if ($wasRunning -and -not $NoRestart) {
        Write-Log "Restarting Jarvis."
        & (Join-Path $PSScriptRoot "stop-jarvis.ps1") | Out-Null
        Start-Sleep -Seconds 1
        & (Join-Path $PSScriptRoot "start-jarvis.ps1") -NoUpdate
    }
} catch {
    Write-Log "Update failed: $($_.Exception.Message)"
    exit 1
}
