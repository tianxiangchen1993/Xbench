@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\XBench\venv\Scripts\python.exe"
if not exist "%PY%" (
  echo [ERROR] XBench Python 3.12 not found.
  pause
  exit /b 1
)
"%PY%" -B -X utf8 origin_check.py
set "EC=%ERRORLEVEL%"
pause
exit /b %EC%
