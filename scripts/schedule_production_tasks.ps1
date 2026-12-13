# Register production scheduled tasks (run elevated, from project root):
#   AITAM Dashboard        - Streamlit at startup, localhost only, behind Caddy
#   AITAM Daily Backup     - scripts\backup_pilot.py daily 18:00
#   AITAM Weekly Restore   - scripts\restore_pilot.py test Sundays 19:00
# Task Scheduler is used (not NSSM): native Windows, no extra binary to audit,
# visible to college IT, same mechanism for app + backup jobs.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { throw ".venv missing - run install_production.bat first" }
$LogDir = Join-Path $Root "logs"
New-Item -ItemType Directory -Force $LogDir | Out-Null

function Register-AitamTask($Name, $ActionArgs, $Trigger, $WorkingDir) {
    $action = New-ScheduledTaskAction -Execute $Py -Argument $ActionArgs -WorkingDirectory $WorkingDir
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName $Name -Action $action -Trigger $Trigger -Settings $settings `
        -User "SYSTEM" -RunLevel Highest -Force | Out-Null
    Write-Output "Registered task: $Name"
}

# App at startup: a small wrapper keeps logs free of personal data (paths/times only via app_check).
Register-AitamTask "AITAM Dashboard" "-m streamlit run app.py --server.address 127.0.0.1 --server.port 8501 --server.headless true" `
    (New-ScheduledTaskTrigger -AtStartup) $Root

Register-AitamTask "AITAM Daily Backup" "scripts\backup_pilot.py" `
    (New-ScheduledTaskTrigger -Daily -At 6:00PM) $Root

# Weekly restore test: newest backup -> disposable test DB, integrity check only.
$restoreCmd = Join-Path $Root "scripts\weekly_restore_test.ps1"
Register-AitamTask "AITAM Weekly Restore Test" "-NoProfile -ExecutionPolicy Bypass -File `"$restoreCmd`"" `
    (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At 7:00PM) $Root
