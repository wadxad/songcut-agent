@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
    where py >nul 2>nul
    if errorlevel 1 (
        python -m venv .venv
    ) else (
        py -3 -m venv .venv
    )
    if errorlevel 1 goto fail
)
"%PY%" -c "import sys; assert sys.version_info >= (3,11)" || goto fail
"%PY%" -c "import songcut_agent.oneclick, onnxruntime, h5py, onnx, imageio_ffmpeg" >nul 2>nul
if errorlevel 1 (
    "%PY%" -m pip install -e ".[scan]" || goto fail
)
where node >nul 2>nul
if errorlevel 1 (
    "%PY%" -c "import nodejs_wheel" >nul 2>nul || "%PY%" -m pip install -e ".[identify]" || echo Optional Node unavailable. Local cuts still work.
)
"%PY%" -X utf8 -m songcut_agent.scan --interactive %*
if errorlevel 1 goto fail
pause
exit /b 0
:fail
echo Please check Python 3.11+, available disk space and network access for initial setup.
pause
exit /b 1
