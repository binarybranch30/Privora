@echo off
rem Stop everything start.cmd started.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" -Stop
