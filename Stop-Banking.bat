@echo off
cd /d "%~dp0"
taskkill /FI "WINDOWTITLE eq Banking API*" /T /F >nul 2>&1
docker compose -f cluster\docker-compose.yml down
echo Stopped. (Data is kept. To also delete data run: docker compose -f cluster\docker-compose.yml down -v)
pause
