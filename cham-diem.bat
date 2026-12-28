@echo off
chcp 65001 >nul
title OCEAN - Cham cau tra loi
cd /d "%~dp0backend"
if not exist ".venv\Scripts\python.exe" goto thieu
set PYTHONUTF8=1
".venv\Scripts\python.exe" -m scripts.eval_answers
goto xong
:thieu
echo Chua thay backend\.venv. Hay cai dat theo README.md truoc.
:xong
echo.
pause
