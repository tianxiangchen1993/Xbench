@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "MPLCONFIGDIR=%LOCALAPPDATA%\XAFS-Plotter\matplotlib"
if not exist "%MPLCONFIGDIR%" mkdir "%MPLCONFIGDIR%" >nul 2>&1

rem --- Find a usable Python: the active Conda env, then py -3, then PATH. ---
set "XAFS_PYTHON="
if defined CONDA_PREFIX if exist "%CONDA_PREFIX%\python.exe" call :try_python "%CONDA_PREFIX%\python.exe"
if not defined XAFS_PYTHON call :try_python py -3
if not defined XAFS_PYTHON call :try_python python

if not defined XAFS_PYTHON (
    echo No working Python 3.10+ was found on this computer.
    echo.
    echo Install Python from https://www.python.org/downloads/ and tick
    echo "Add python.exe to PATH" during setup, then run this file again.
    echo If you use Conda, activate the environment first, then run this file
    echo from that Anaconda Prompt.
    echo.
    pause
    exit /b 9009
)

echo Starting XAFS Plotter with %XAFS_PYTHON%
echo.

%XAFS_PYTHON% xafs_gui.py
set "EXITCODE=%ERRORLEVEL%"

if not "%EXITCODE%"=="0" (
    echo.
    echo XAFS Plotter stopped with exit code %EXITCODE%.
    echo The reason is printed above - please read that message rather than
    echo assuming a missing package.
    echo.
    pause
)

exit /b %EXITCODE%

rem --- Set XAFS_PYTHON to "%*" when that command runs Python 3.10 or newer. ---
:try_python
%* -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 set "XAFS_PYTHON=%*"
goto :eof
