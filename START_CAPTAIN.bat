@echo off
setlocal
cd /d "%~dp0"

set "TASK=%*"
if "%TASK%"=="" set "TASK=Review the NovelClaw workspace and propose the next bounded improvement."

echo Starting NovelClaw Captain Fleet...
powershell -NoProfile -ExecutionPolicy Bypass -File ".\scripts\captain-fleet.ps1" -Task "%TASK%" -Level standard
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
  echo Captain Fleet failed with exit code %EXIT_CODE%.
  pause
)
exit /b %EXIT_CODE%
