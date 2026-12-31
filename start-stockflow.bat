@echo off
rem Starts the database and the website. Double-click to run.
title StockFlow - keep this window open
cd /d "%~dp0"

curl -s -o nul http://127.0.0.1:8000/
if not errorlevel 1 (
  start "" http://127.0.0.1:8000/
  exit /b 0
)

docker info >nul 2>&1
if errorlevel 1 (
  echo Starting Docker Desktop. This can take a minute or two.
  docker desktop start
)
docker compose up -d --wait
if errorlevel 1 (
  echo.
  echo The database did not start. Open Docker Desktop, wait until it says
  echo it is running, and then double-click this file again.
  pause
  exit /b 1
)

echo.
echo StockFlow is running at http://127.0.0.1:8000/
echo Keep this window open. Close it to stop the website.
echo.
rem Opens the browser once the server has had time to start.
start "" /b cmd /c "ping -n 6 127.0.0.1 >nul & start http://127.0.0.1:8000/"
.venv\Scripts\python manage.py runserver 127.0.0.1:8000
pause
