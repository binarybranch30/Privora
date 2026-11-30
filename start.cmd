@echo off
rem Set up and start Privora. Options: -SandboxOnly  -NoBrowser
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" %*
