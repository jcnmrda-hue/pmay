@echo off
setlocal
cd /d "%~dp0"
call "%~dp0resolve_python_env.bat"
if errorlevel 1 (
  echo Run run_windows.bat once first to install the application environment.
  pause
  exit /b 1
)
"%PMAY_VENV%\Scripts\python.exe" diagnostics.py
if errorlevel 1 goto :failed
"%PMAY_VENV%\Scripts\python.exe" verify_installation.py
if errorlevel 1 goto :failed
echo.
echo All diagnostic checks passed.
pause
exit /b 0
:failed
echo.
echo Diagnostic failed. Do not delete the database or encryption key.
pause
exit /b 1
