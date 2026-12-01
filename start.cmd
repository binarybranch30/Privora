@echo off
rem Set up and start Privora. Options: -SandboxOnly  -NoBrowser
if not exist "%~dp0scripts\start.ps1" (
  echo scripts\start.ps1 is missing from this folder: "%~dp0"
  echo Run "git status". If it shows the file as deleted, restore it with: git checkout -- scripts/start.ps1
  echo If it keeps disappearing, check Windows Security, Protection history, for a quarantined file.
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" %*
