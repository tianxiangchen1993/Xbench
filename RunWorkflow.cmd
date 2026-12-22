@echo off
setlocal EnableExtensions
title XBench workflow
REM Drag a raw data folder onto this file, or run:
REM     RunWorkflow.cmd "C:\path\to\data" [--config settings.json] [--no-origin]
REM     RunWorkflow.cmd --check
REM     RunWorkflow.cmd demo
REM     RunWorkflow.cmd examples
REM ASCII only on purpose. See _setup_env.cmd for why.

if "%~1"=="" (
    echo Drag a raw data folder onto RunWorkflow.cmd, or type:
    echo     RunWorkflow.cmd "C:\path\to\data"
    echo     RunWorkflow.cmd --check
    echo     RunWorkflow.cmd demo
    echo     RunWorkflow.cmd examples
    pause
    exit /b 1
)

pushd "%~dp0"
call "%~dp0_setup_env.cmd"
set "CODE=%ERRORLEVEL%"
popd
if not "%CODE%"=="0" (
    pause
    exit /b 1
)
set "PY=%LOCALAPPDATA%\XBench\venv\Scripts\python.exe"

if /i "%~1"=="demo" goto :demo
if /i "%~1"=="examples" goto :examples
"%PY%" -X utf8 "%~dp0Workflow\run_workflow.py" %*
goto :finish

:demo
set "DEMO=%USERPROFILE%\Documents\XBench_demo"
if not exist "%DEMO%" "%PY%" -X utf8 "%~dp0Workflow\make_demo_data.py" "%DEMO%"
"%PY%" -X utf8 "%~dp0Workflow\run_workflow.py" "%DEMO%"
goto :finish

:examples
if not exist "%~dp0Workflow\example_data" (
    echo Workflow\example_data is missing. It comes with the Xbench-windows zip file.
    pause
    exit /b 1
)
set "DEMO=%USERPROFILE%\Documents\XBench_examples"
if not exist "%DEMO%" xcopy "%~dp0Workflow\example_data" "%DEMO%\" /E /I /Q
"%PY%" -X utf8 "%~dp0Workflow\run_workflow.py" "%DEMO%"

:finish
set "CODE=%ERRORLEVEL%"
pause
exit /b %CODE%
