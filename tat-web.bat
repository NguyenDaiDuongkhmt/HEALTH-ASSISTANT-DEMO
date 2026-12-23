@echo off
chcp 65001 >nul
title OCEAN
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\web.ps1" -Stop
echo.
pause
