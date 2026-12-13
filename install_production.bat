@echo off
REM AITAM production install (college lab PC, pilot mode, real data local).
REM Auto-start choice: Windows Task Scheduler (NOT NSSM) - native to Windows,
REM no extra binary to download/audit, runs at startup, visible to college IT
REM in Task Scheduler, and can run backup/restore jobs the same way.
REM Run as Administrator. Python 3.12 must already be installed.
setlocal EnableDelayedExpansion
cd /d "%~dp0"
net session >nul 2>&1
if errorlevel 1 (
  echo ERROR: right-click this file and choose "Run as administrator".
  pause
  exit /b 1
)

echo [1/6] Virtual environment (.venv, Python 3.12)...
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv || python -m venv .venv
  if errorlevel 1 ( echo ERROR: Python 3.12 venv creation failed. & pause & exit /b 1 )
)
call ".venv\Scripts\activate.bat"

echo [2/6] Pinned dependencies (runtime only, from requirements.txt)...
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 ( echo ERROR: pip install failed. & pause & exit /b 1 )

echo [3/6] Data folders...
if not exist "data" mkdir "data"
if not exist "data\backups" mkdir "data\backups"
if not exist "logs" mkdir "logs"
REM Restrict data\ to Administrators + SYSTEM only (real student data):
icacls "data" /inheritance:r /grant:r "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F" >nul
if not exist "data\pilot.db" (
  echo Creating empty pilot database (schema + config only, NO demo users)...
  set APP_MODE=pilot
  python -c "from src.db import get_connection, init_schema; c=get_connection(); init_schema(c); c.close()"
)
echo NOTE: only Administrators/SYSTEM can read data\. Do not grant Users access.

echo [4/6] Environment check (app_check)...
set APP_MODE=pilot
set PRODUCTION=1
python -m app_check
echo NOTE: production guard FAILs above are expected until IQAC settings are
echo confirmed (scripts\confirm_settings_iqac.py) and pilot users exist.

echo [5/6] Scheduled tasks: app at startup, daily backup, weekly restore test...
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\schedule_production_tasks.ps1"
call ".venv\Scripts\activate.bat"

echo [6/6] Create pilot users (interactive, PBKDF2, no defaults)...
echo Each user sets their OWN temporary password; first login forces a change.
echo Use real per-person usernames - demo usernames are refused in production.
set /p UCOUNT=How many pilot users to create now? [0-9]:
if "%UCOUNT%"=="" set UCOUNT=0
for /L %%I in (1,1,%UCOUNT%) do (
  set /p UNAME=Username %%I:
  set /p UROLE=Role %%I (director_iqac^|hod^|exam_cell^|tpo^|mentor^):
  set /p UDEPT=Department code %%I (ALL or e.g. CSD^):
  python scripts\create_pilot_user.py "!UNAME!" "!UROLE!" "!UDEPT!"
)

echo.
echo DONE. Next (see docs\production-install.md):
echo  1. Copy deploy\Caddyfile.example to deploy\Caddyfile, install Caddy,
echo     trust its internal CA on lab PCs, start Caddy (HTTPS :443).
echo  2. Run scripts\configure_firewall_lab.ps1 -LabSubnet ^<college lab subnet^>
echo  3. IQAC: run scripts\confirm_settings_iqac.py (APP_MODE=pilot).
echo  4. Re-run: python -m app_check  (must pass in production mode)
echo  5. Start with run_production.bat. Data and backups stay on this PC.
pause
endlocal
