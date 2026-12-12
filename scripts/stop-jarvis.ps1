# Stop the Jarvis core (whatever is listening on 127.0.0.1:8765) and close its HUD window.

$conn = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue
if (-not $conn) {
    Write-Output "Jarvis isn't running."
    exit 0
}
$conn | Select-Object -ExpandProperty OwningProcess -Unique | ForEach-Object { Stop-Process -Id $_ -Force }
# The HUD window uses its own Edge profile, so this closes only Jarvis's window.
Get-CimInstance Win32_Process -Filter "Name = 'msedge.exe'" |
    Where-Object { $_.CommandLine -like "*Documents\Jarvis\shell*" } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Write-Output "Jarvis stopped."
