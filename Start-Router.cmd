@echo off
cd /d "%~dp0"
if not exist startup mkdir startup
docker compose up --build -d --wait
if errorlevel 1 (
  docker compose logs --tail=45
  pause
  exit /b 1
)
docker compose port router 8766
echo Default local address http://127.0.0.1:18766
pause
