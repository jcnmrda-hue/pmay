@echo off
setlocal
cd /d "%~dp0"
call "%~dp0resolve_python_env.bat"
if errorlevel 1 (
  echo Run run_windows.bat once to install the application environment.
  pause
  exit /b 1
)
"%PMAY_VENV%\Scripts\python.exe" -m unittest discover -s tests -v
if errorlevel 1 exit /b 1
"%PMAY_VENV%\Scripts\python.exe" verify_status_resolution.py
if errorlevel 1 exit /b 1
echo All PMAY v9.5 status, Geo-tagging, and Payment Sheet tests passed.
pause
endlocal
