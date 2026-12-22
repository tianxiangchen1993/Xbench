@echo off
setlocal EnableExtensions
title XBench
cd /d "%~dp0"

REM ASCII only on purpose. See _setup_env.cmd for why.

call "%~dp0_setup_env.cmd"
if errorlevel 1 (
    echo.
    pause
    exit /b 1
)

echo [INFO] Dependencies OK. Starting XBench...
echo.
"%LOCALAPPDATA%\XBench\venv\Scripts\python.exe" -m xbench_app

set "CODE=%ERRORLEVEL%"
if not "%CODE%"=="0" (
    echo.
    echo ============================================================
    echo [ERROR] XBench exited with code %CODE%
    echo ============================================================
    echo Copy the text above when reporting the problem.
    pause
    exit /b %CODE%
)
endlocal
exit /b 0
