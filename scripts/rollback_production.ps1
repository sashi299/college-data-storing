# Rollback data to a pre-upgrade snapshot (run elevated, from project root).
# Usage: powershell -ExecutionPolicy Bypass -File scripts\rollback_production.ps1 -SnapshotPath data\backups\pre-upgrade_YYYYMMDD_HHMMSS
param([Parameter(Mandatory = $true)][string]$SnapshotPath)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path (Join-Path $SnapshotPath "pilot.db"))) { throw "Snapshot has no pilot.db: $SnapshotPath" }

Stop-ScheduledTask -TaskName "AITAM Dashboard" -ErrorAction SilentlyContinue
Copy-Item (Join-Path $SnapshotPath "pilot.db") (Join-Path $Root "data\pilot.db") -Force
if (Test-Path (Join-Path $SnapshotPath "pilot_users.json")) {
    Copy-Item (Join-Path $SnapshotPath "pilot_users.json") (Join-Path $Root "data\pilot_users.json") -Force
}
$Py = Join-Path $Root ".venv\Scripts\python.exe"
$env:APP_MODE = "pilot"; $env:PRODUCTION = "1"
& $Py -m app_check
Write-Output "Rollback data restored from $SnapshotPath. Restart with:"
Write-Output "  Start-ScheduledTask -TaskName 'AITAM Dashboard'"
Write-Output "Code rollback: re-copy the previous version folder over this one (data\ untouched)."
