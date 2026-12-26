@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" call Songcut.cmd --check
if not exist "%PY%" exit /b 1
"%PY%" -m pip install -e ".[whisper]" && "%PY%" -X utf8 -m songcut_desktop --setup-whisper
pause
