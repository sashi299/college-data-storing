# Weekly restore test: newest pilot backup -> disposable DB + integrity check.
# Logs only file names/timestamps/results - no personal data.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Py = Join-Path $Root ".venv\Scripts\python.exe"
$BackupDir = Join-Path $Root "data\backups"
$LogDir = Join-Path $Root "logs"
New-Item -ItemType Directory -Force $LogDir | Out-Null
$log = Join-Path $LogDir "restore-test.log"
$ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
$newest = Get-ChildItem $BackupDir -Filter "pilot_*.db" -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $newest) {
    Add-Content $log "[$ts] RESTORE TEST FAILED - no backup found"
    exit 1
}
$target = Join-Path $env:TEMP "aitam-restore-test.db"
& $Py (Join-Path $Root "scripts\restore_pilot.py") $newest.FullName --target $target 2>&1 |
    ForEach-Object { Add-Content $log "[$ts] $_" }
if ($LASTEXITCODE -eq 0) { Add-Content $log "[$ts] RESTORE TEST PASSED ($($newest.Name))" ; exit 0 }
Add-Content $log "[$ts] RESTORE TEST FAILED ($($newest.Name))"
exit 1
