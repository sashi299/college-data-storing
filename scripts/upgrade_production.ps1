# Upgrade on the lab PC (run elevated, from project root).
# Usage: powershell -ExecutionPolicy Bypass -File scripts\upgrade_production.ps1 -SourcePath D:\aitam-new-version
param([Parameter(Mandatory = $true)][string]$SourcePath)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path (Join-Path $SourcePath "app.py"))) { throw "SourcePath does not contain app.py" }

Stop-ScheduledTask -TaskName "AITAM Dashboard" -ErrorAction SilentlyContinue
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$snap = Join-Path $Root "data\backups\pre-upgrade_$stamp"
New-Item -ItemType Directory -Force $snap | Out-Null
Copy-Item (Join-Path $Root "data\pilot.db") $snap -ErrorAction SilentlyContinue
Copy-Item (Join-Path $Root "data\pilot_users.json") $snap -ErrorAction SilentlyContinue
Write-Output "Pre-upgrade snapshot: $snap"

# Copy code only - never overwrite data\ or logs\ from the source folder.
Get-ChildItem $SourcePath -Exclude @("data", "logs", ".venv", ".git") |
    ForEach-Object { Copy-Item $_.FullName -Destination $Root -Recurse -Force }

$Py = Join-Path $Root ".venv\Scripts\python.exe"
& $Py -m pip install -r (Join-Path $Root "requirements.txt")
$env:APP_MODE = "pilot"; $env:PRODUCTION = "1"
& $Py -m app_check
if ($LASTEXITCODE -ne 0) {
    Write-Output "app_check FAILED after upgrade - run scripts\rollback_production.ps1 -SnapshotPath `"$snap`""
    exit 1
}
Write-Output "Upgrade OK. Dashboard task still stopped - start it with:"
Write-Output "  Start-ScheduledTask -TaskName 'AITAM Dashboard'"
Write-Output "Rollback if needed: scripts\rollback_production.ps1 -SnapshotPath `"$snap`""
