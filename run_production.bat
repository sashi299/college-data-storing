@echo off
REM Production pilot on ONE college lab PC: Streamlit on localhost ONLY,
REM HTTPS to the LAN is terminated by Caddy (deploy/Caddyfile.example).
REM Never expose port 8501 directly; firewall allows 443 from lab subnet only.
cd /d "%~dp0"
if not exist ".venv\Scripts\activate.bat" (
  echo ERROR: .venv missing. Run install_production.bat first.
  pause
  exit /b 1
)
call ".venv\Scripts\activate.bat"
set APP_MODE=pilot
set PRODUCTION=1
if exist "deploy\Caddyfile" set AITAM_BEHIND_HTTPS_PROXY=1
echo Starting PRODUCTION dashboard behind Caddy at https://dashboard.internal.campus
echo Streamlit bound to 127.0.0.1:8501 only. Real data stays on this PC.
streamlit run app.py --server.address 127.0.0.1 --server.port 8501 --server.headless true
pause
