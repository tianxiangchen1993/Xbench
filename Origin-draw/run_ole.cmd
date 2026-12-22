@echo off

setlocal

chcp 65001 >nul

cd /d "%~dp0"

if "%~1"=="" (

  call "%~dp0RunOrigin.cmd"

  exit /b

)

"%LOCALAPPDATA%\XBench\venv\Scripts\python.exe" -X utf8 "%~dp0ole_pipeline.py" %*

exit /b %errorlevel%

