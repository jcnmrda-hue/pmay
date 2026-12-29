@echo off
setlocal
cd /d "%~dp0"
call "%~dp0resolve_python_env.bat"
if errorlevel 1 (
  echo Run run_windows.bat once to create the application environment.
  pause
  exit /b 1
)
"%PMAY_VENV%\Scripts\python.exe" backup_database.py
if errorlevel 1 echo Backup failed. Read the error above.
pause
endlocal
