@echo off
setlocal
cd /d "%~dp0"
title PMAY NMRDA v9.5.3 – Docker Start
where docker >nul 2>nul
if errorlevel 1 (
  echo Docker is not installed.
  echo Install Docker Desktop from https://www.docker.com/products/docker-desktop/ then restart this file.
  pause
  exit /b 1
)
docker info >nul 2>nul
if errorlevel 1 (
  echo Docker Desktop is installed but is not running.
  if exist "%ProgramFiles%\Docker\Docker\Docker Desktop.exe" start "" "%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
  echo Waiting for Docker Engine...
  for /l %%i in (1,1,60) do (
    timeout /t 2 /nobreak >nul
    docker info >nul 2>nul
    if not errorlevel 1 goto :docker_ready
  )
  echo Docker Engine did not start. Open Docker Desktop and try again.
  pause
  exit /b 1
)
:docker_ready
docker compose version >nul 2>nul
if errorlevel 1 (
  echo Docker Compose v2 is required. Update Docker Desktop and try again.
  pause
  exit /b 1
)
if not exist ".env" copy ".env.example" ".env" >nul
if not exist "logs" mkdir "logs"
echo Building and starting PMAY NMRDA. First run downloads the container and project packages.
docker compose up --build -d
if errorlevel 1 (
  echo Startup failed. Showing recent container logs:
  docker compose logs --tail=100
  pause
  exit /b 1
)
start "PMAY NMRDA Dashboard" http://localhost:8501
echo Dashboard: http://localhost:8501
echo Stop with: docker compose down
pause
endlocal
