@echo off
setlocal
cd /d "%~dp0"
title PMAY NMRDA v9.5.3 – One Click Start
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_and_run_windows.ps1"
if errorlevel 1 (
  echo.
  echo PMAY could not start. Read the latest log inside the logs folder.
  pause
)
endlocal
