@echo off
setlocal
cd /d "%~dp0"
title Banking System - Launcher
echo ==================================================
echo   Distributed Banking System (CockroachDB 3 nodes)
echo ==================================================

echo [1/6] Checking Docker...
docker info >nul 2>&1
if errorlevel 1 (
  echo ERROR: Docker Desktop is not running. Start Docker Desktop, then run this again.
  pause
  exit /b 1
)

echo [2/6] Checking Python...
where python >nul 2>&1
if errorlevel 1 (
  echo ERROR: Python is not installed or not in PATH. Install Python 3.10+ and tick "Add to PATH".
  pause
  exit /b 1
)

echo [3/6] Starting CockroachDB nodes + HAProxy...
docker compose -f cluster\docker-compose.yml up -d
if errorlevel 1 (
  echo ERROR: docker compose failed. See the message above.
  pause
  exit /b 1
)

echo Waiting for the cluster to be ready (up to 2 minutes)...
set /a n=0
:wait_db
curl.exe -s -f "http://localhost:8080/health?ready=1" >nul 2>&1
if not errorlevel 1 goto db_ok
set /a n+=1
if %n% geq 60 (
  echo ERROR: cluster did not become ready. Run: docker compose -f cluster\docker-compose.yml logs
  pause
  exit /b 1
)
timeout /t 2 /nobreak >nul
goto wait_db
:db_ok

set /a n=0
:wait_ha
curl.exe -s -f "http://localhost:8404/stats" >nul 2>&1
if not errorlevel 1 goto ha_ok
set /a n+=1
if %n% geq 30 (
  echo ERROR: HAProxy did not start.
  pause
  exit /b 1
)
timeout /t 2 /nobreak >nul
goto wait_ha
:ha_ok

echo [4/6] Preparing Python environment...
if not exist ".venv\Scripts\python.exe" python -m venv .venv
".venv\Scripts\python.exe" -m pip install -q -r app\requirements.txt
if errorlevel 1 (
  echo ERROR: pip install failed.
  pause
  exit /b 1
)

echo [5/6] Creating the bank database and tables...
pushd app
..\.venv\Scripts\python.exe -m app.cli init-db
set RC=%errorlevel%
popd
if not "%RC%"=="0" (
  echo ERROR: init-db failed.
  pause
  exit /b 1
)

echo [6/6] Starting the API on http://localhost:8000 ...
start "Banking API" cmd /k "cd /d %~dp0app && ..\.venv\Scripts\python.exe -m app.cli serve"

set /a n=0
:wait_api
curl.exe -s -f "http://localhost:8000/health" >nul 2>&1
if not errorlevel 1 goto api_ok
set /a n+=1
if %n% geq 30 (
  echo ERROR: the API did not start. Check the "Banking API" window.
  pause
  exit /b 1
)
timeout /t 1 /nobreak >nul
goto wait_api
:api_ok

if not exist "%USERPROFILE%\Desktop\Banking System.lnk" (
  powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Banking System.lnk'); $s.TargetPath='%~dp0Start-Banking.bat'; $s.WorkingDirectory='%~dp0'; $s.IconLocation='%~dp0app.ico'; $s.Save()" >nul 2>&1
  echo Desktop shortcut "Banking System" created.
)

echo.
echo ---------------- DEMO ----------------
".venv\Scripts\python.exe" demo.py
echo --------------------------------------
echo.
echo API ............ http://localhost:8000/health
echo DB Console ..... http://localhost:8080
echo HAProxy stats .. http://localhost:8404/stats
echo.
echo To stop everything run Stop-Banking.bat
start "" "http://localhost:8404/stats"
pause
