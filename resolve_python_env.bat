@echo off
rem Resolve the project-specific Python environment. Long Windows paths use
rem a short environment under %LOCALAPPDATA% and store only its ASCII token.
set "PMAY_VENV_TOKEN=.venv"
if exist "%~dp0.pmay_venv_path.txt" set /p PMAY_VENV_TOKEN=<"%~dp0.pmay_venv_path.txt"
if /i "%PMAY_VENV_TOKEN%"==".venv" (
  set "PMAY_VENV=%~dp0.venv"
) else (
  set "PMAY_VENV=%LOCALAPPDATA%\PMAY\%PMAY_VENV_TOKEN%"
)
if not exist "%PMAY_VENV%\Scripts\python.exe" exit /b 1
exit /b 0
