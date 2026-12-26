@echo off
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
set "PYTHONUTF8=1"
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
if /i "%~1"=="--check" goto desktop
if not "%~1"=="" goto scan
:desktop
"%PY%" -c "import songcut_desktop.agent_studio, onnxruntime, h5py, onnx, playwright, mcp, nodejs_wheel; from songcut_desktop.__main__ import configure_media; configure_media()" >nul 2>nul
if errorlevel 1 (
    "%PY%" -m pip install -e ".[desktop,scan,identify,mcp]" || goto fail
)
if /i "%~1"=="--check" goto launch
"%PY%" -m songcut_agent.scan --setup --device cpu || echo Model setup incomplete. Manual editing remains available.
:launch
"%PY%" -m songcut_desktop %*
if errorlevel 1 goto fail
exit /b 0
:scan
"%PY%" -c "import songcut_agent.oneclick, onnxruntime, h5py, onnx, imageio_ffmpeg" >nul 2>nul
if errorlevel 1 (
    "%PY%" -m pip install -e ".[scan]" || goto fail
)
where node >nul 2>nul
if errorlevel 1 (
    "%PY%" -c "import nodejs_wheel" >nul 2>nul || "%PY%" -m pip install -e ".[identify]" || echo Optional Node unavailable. Local cuts still work.
)
"%PY%" -m songcut_agent.scan --interactive %*
if errorlevel 1 goto fail
pause
exit /b 0
:fail
echo Please check Python 3.11+ x64, available disk space and network access for initial setup.
pause
exit /b 1
