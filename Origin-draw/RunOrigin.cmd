@echo off
chcp 65001 >nul
setlocal EnableExtensions
title Origin Total Scattering

cd /d "%~dp0"

REM ============================================================
REM Origin Total Scattering GUI Launcher
REM Shared XBench venv: %LOCALAPPDATA%\XBench\venv
REM ============================================================

set "VENV=%LOCALAPPDATA%\XBench\venv"
set "PYTHON_EXE=%VENV%\Scripts\python.exe"

REM ------------------------------------------------------------
REM 1. Check shared venv exists
REM ------------------------------------------------------------
if not exist "%PYTHON_EXE%" (
    echo ============================================================
    echo [Error] XBench environment not found.
    echo.
    echo Expected path:
    echo   %PYTHON_EXE%
    echo.
    echo Run RunXBench.cmd in the XBench installation folder first.
    echo ============================================================
    pause
    exit /b 1
)

REM ------------------------------------------------------------
REM 2. Display Python version
REM ------------------------------------------------------------
echo ============================================================
echo Origin Total Scattering
echo ============================================================
echo.
"%PYTHON_EXE%" -c "import sys; print('[INFO] Python', sys.version.split()[0]); print('[INFO]', sys.executable)"
echo.

REM ------------------------------------------------------------
REM 3. Check entry scripts exist
REM ------------------------------------------------------------
if not exist "origin_gui_pyside.py" (
    echo [Error] origin_gui_pyside.py Not found.
    echo Current directory: %CD%
    pause
    exit /b 1
)

if not exist "origin_gui_app.py" (
    echo [Error] origin_gui_app.py not found.
    pause
    exit /b 1
)

REM ------------------------------------------------------------
REM 4. Default: React + Astryx web UI (origin_web_app.py).
REM    "legacy" argument or a missing web build falls back to PySide6/tkinter.
REM ------------------------------------------------------------
if /i not "%~1"=="legacy" (
    if exist "web\dist\index.html" (
        echo [INFO] Starting the web interface. Close the window to exit.
        echo.
        "%PYTHON_EXE%" origin_web_app.py
        goto :finish
    )
    echo [INFO] Web build missing. Starting the desktop interface. Run npm ci and npm run build in the web directory to restore it.
    echo.
)

echo Checking PySide6 availability...
"%PYTHON_EXE%" -c "import PySide6" 2>nul
if errorlevel 1 (
    echo [INFO] PySide6 unavailable. Starting the tkinter interface.
    echo.
    "%PYTHON_EXE%" origin_gui_app.py
) else (
    echo [INFO] Starting the PySide6 interface.
    echo.
    "%PYTHON_EXE%" origin_gui_pyside.py
)

:finish
set "EXIT_CODE=%ERRORLEVEL%"

if not "%EXIT_CODE%"=="0" (
    echo.
    echo ============================================================
    echo [Error] The interface exited with code %EXIT_CODE%
    echo ============================================================
    echo Keep the diagnostic output for troubleshooting.
    pause
    exit /b %EXIT_CODE%
)

endlocal
exit /b 0
