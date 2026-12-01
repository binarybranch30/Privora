@echo off
rem Stop everything start.cmd started.
if not exist "%~dp0scripts\start.ps1" (
  echo scripts\start.ps1 is missing from this folder; restore it with: git checkout -- scripts/start.ps1
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" -Stop
