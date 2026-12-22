@echo off
setlocal EnableExtensions
title XBench - OriginPro support
cd /d "%~dp0"

REM OriginPro export is optional. Without it, scanning, previewing
REM and PNG export all still work. This script prepares the same
REM environment as the main launcher, so it can be run first.

call "%~dp0_setup_env.cmd"
if errorlevel 1 (
    echo.
    pause
    exit /b 1
)

set "PY=%LOCALAPPDATA%\XBench\venv\Scripts\python.exe"

"%PY%" -c "import sys; v=sys.version_info; ok=(v.major,v.minor)==(3,12) and sys.maxsize>2**32; print('[INFO] originpro requires 64-bit CPython 3.12'); sys.exit(0 if ok else 1)"
if errorlevel 1 (
    echo.
    echo [ERROR] This environment is not 64-bit CPython 3.12.
    echo         Delete it and let the launcher rebuild it:
    echo         %LOCALAPPDATA%\XBench\venv
    pause
    exit /b 1
)

echo Installing originpro...
REM A uv-created venv has no pip, so use uv when it is there and fall back to
REM pip only for a venv built with `py -m venv`, which does ship pip.
where uv >nul 2>nul
if errorlevel 1 (
    "%PY%" -m pip install originpro pywin32
) else (
    uv pip install --python "%PY%" originpro pywin32
)
if errorlevel 1 (
    echo.
    echo [WARN] Install failed. XBench still works for scan / preview / PNG.
    pause
    exit /b 1
)

"%PY%" -c "import originpro as op; print('[OK] originpro', op.__file__)"
echo.
echo Done. Click "detect OriginPro" in step 3 of XBench to confirm.
pause
endlocal
