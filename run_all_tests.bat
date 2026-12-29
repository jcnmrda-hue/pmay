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
if errorlevel 1 goto :failed
"%PMAY_VENV%\Scripts\python.exe" verify_installation.py
if errorlevel 1 goto :failed
echo.
echo All tests and database checks passed.
pause
exit /b 0
:failed
echo.
echo Tests or database checks failed. Read the output before continuing.
pause
exit /b 1
