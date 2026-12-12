# Add a "Jarvis" shortcut to the desktop (and, with -Startup, start Jarvis at sign-in).
#   powershell -ExecutionPolicy Bypass -File scripts\install-shortcuts.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\install-shortcuts.ps1 -Startup
#   powershell -ExecutionPolicy Bypass -File scripts\install-shortcuts.ps1 -RemoveStartup

param([switch]$Startup, [switch]$RemoveStartup)

$start = Join-Path $PSScriptRoot "start-jarvis.ps1" | Resolve-Path
$shell = New-Object -ComObject WScript.Shell
$startupLink = Join-Path ([Environment]::GetFolderPath("Startup")) "Jarvis.lnk"

function New-JarvisLink([string]$path) {
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
    $link.Arguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$start`""
    $link.WorkingDirectory = Split-Path $start
    $link.IconLocation = "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe,0"
    $link.Description = "Jarvis Jr. Pro Max"
    $link.WindowStyle = 7  # minimised: no console flash
    $link.Save()
}

if ($RemoveStartup) {
    Remove-Item $startupLink -ErrorAction SilentlyContinue
    Write-Output "Jarvis no longer starts at sign-in."
    exit 0
}

$desktop = Join-Path ([Environment]::GetFolderPath("Desktop")) "Jarvis.lnk"
New-JarvisLink $desktop
Write-Output "Desktop shortcut: $desktop"

if ($Startup) {
    New-JarvisLink $startupLink
    Write-Output "Jarvis will start when you sign in (remove with -RemoveStartup)."
}
