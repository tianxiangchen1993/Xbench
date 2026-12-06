@echo off
REM ============================================================
REM  Shared environment setup, called by both launchers.
REM
REM  The venv lives OUTSIDE this folder, under
REM      %LOCALAPPDATA%\XBench\venv
REM  because a virtualenv records the ABSOLUTE path of its Python.
REM  A .venv inside a OneDrive-synced folder gets replaced by the
REM  copy from whichever machine synced last, and then points at an
REM  interpreter that does not exist here.  That is what produced:
REM      No Python at 'C:\Users\tianx\AppData\Roaming\uv\python\...'
REM
REM  ASCII only: cmd.exe mis-tokenises non-ASCII inside quoted
REM  arguments after chcp 65001.
REM ============================================================

set "ENV_ROOT=%LOCALAPPDATA%\XBench\venv"
set "PY=%ENV_ROOT%\Scripts\python.exe"
set "XB_READY="

if exist "%PY%" (
    "%PY%" -c "import sys" >nul 2>nul
    if errorlevel 1 (
        echo [WARN] The interpreter at %ENV_ROOT% does not run. Rebuilding.
        rmdir /s /q "%ENV_ROOT%" 2>nul
    )
)

if not exist "%PY%" (
    where uv >nul 2>nul
    if errorlevel 1 (
        echo [ERROR] uv was not found, and there is no usable environment.
        echo.
        echo   Option A - install uv, then run this again:
        echo     powershell -c "irm https://astral.sh/uv/install.ps1 ^| iex"
        echo.
        echo   Option B - build it by hand:
        echo     py -3.12 -m venv "%ENV_ROOT%"
        echo.
        exit /b 1
    )
    echo Creating a Python 3.12 environment at:
    echo   %ENV_ROOT%
    echo.
    REM --clear replaces an existing directory. Without it uv refuses when a
    REM stale folder survives rmdir, which happens when OneDrive holds a lock
    REM on cloud-only placeholder files.
    uv venv --clear --python 3.12 "%ENV_ROOT%"
    if errorlevel 1 (
        echo [ERROR] Could not create the environment.
        echo         A 64-bit CPython 3.12 is required.
        exit /b 1
    )
)

"%PY%" -c "import sys; print('[INFO] Python', sys.version.split()[0], 'x64' if sys.maxsize>2**32 else 'x86'); print('[INFO]', sys.executable)"
if errorlevel 1 (
    echo [ERROR] The environment is still unusable. Delete this folder and retry:
    echo         %ENV_ROOT%
    exit /b 1
)

"%PY%" -c "import PySide6, matplotlib, numpy, docx, pptx, xbench_app" >nul 2>nul
if errorlevel 1 (
    echo.
    echo Installing XBench and its GUI dependencies...
    echo.
    where uv >nul 2>nul
    if errorlevel 1 (
        "%PY%" -m pip install -e ".[gui,plot,report]"
    ) else (
        uv pip install --python "%PY%" -e ".[gui,plot,report]"
    )
    if errorlevel 1 (
        echo.
        echo [ERROR] Dependency installation failed. Copy the log above.
        exit /b 1
    )
    "%PY%" -c "import PySide6, matplotlib, numpy, docx, pptx, xbench_app"
    if errorlevel 1 (
        echo.
        echo [ERROR] Imports still fail after installing.
        exit /b 1
    )
)

set "XB_READY=1"
exit /b 0
