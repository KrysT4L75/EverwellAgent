@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0everwell\scripts\start.ps1" -Web %*
if errorlevel 1 (
  echo Everwell did not start. Check the message above.
  pause
  exit /b 1
)
