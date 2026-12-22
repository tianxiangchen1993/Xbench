@echo off
setlocal EnableExtensions
title XBench - repair environment
cd /d "%~dp0"

REM ============================================================
REM  Repairs the two things that make a workbench exit at once.
REM
REM  1. XAS: customtkinter was installed by uv in its default
REM     hardlink mode.  cloud storage's cloud-files filter refuses that
REM     (os error 396) part-way through, leaving the package
REM     DIRECTORY on disk with no __init__.py.  Python then imports
REM     it as an empty namespace package, so the crash surfaces
REM     three modules later as
REM         AttributeError: module 'customtkinter' has no
REM         attribute 'set_appearance_mode'
REM     Fix: delete the remains, reinstall in copy mode.
REM
REM  2. TOPAS: PyQt6 was installed next to PySide6.  matplotlib's
REM     backend_qtagg binds to whichever it finds first and prefers
REM     PyQt6, so the plot canvas and the main window ended up on
REM     different bindings:
REM         TypeError: setParent(self, parent: QWidget or None):
REM         argument 1 has unexpected type 'MainWindow'
REM     Fix: remove PyQt6; one binding per environment.
REM
REM  Safe to run repeatedly.  ASCII only, see _setup_env.cmd.
REM ============================================================

REM Copy mode for every uv call below.  Its absence is what caused (1).
set "UV_LINK_MODE=copy"

set "REPAIRED="

call :repair "%LOCALAPPDATA%\XBench\venv"
call :repair "%~dp0.venv"

if not defined REPAIRED (
    echo.
    echo [ERROR] No XBench environment found.
    echo         Start XBench once to build one, then run this again.
    echo.
    pause
    exit /b 1
)

echo.
echo Done. Start XBench again and open both workbenches.
echo.
pause
exit /b 0


:repair
set "ENV=%~1"
set "PY=%ENV%\Scripts\python.exe"
set "SP=%ENV%\Lib\site-packages"
if not exist "%PY%" goto :eof
set "REPAIRED=1"

echo.
echo ============================================================
echo Repairing %ENV%
echo ============================================================

echo [1/4] Removing any half-installed customtkinter...
if exist "%SP%\customtkinter" rmdir /s /q "%SP%\customtkinter"
for /d %%D in ("%SP%\customtkinter-*") do rmdir /s /q "%%D"

echo [2/4] Removing PyQt6 so only PySide6 is left...
where uv >nul 2>nul
if errorlevel 1 (
    "%PY%" -m pip uninstall -y PyQt6 PyQt6-Qt6 PyQt6-sip >nul 2>nul
) else (
    uv pip uninstall --python "%PY%" PyQt6 PyQt6-Qt6 PyQt6-sip >nul 2>nul
)

echo [3/4] Installing the dependencies of all three tools...
set "PKGS=customtkinter pandas pyyaml python-docx python-pptx openpyxl xlrd PySide6 matplotlib numpy reportlab pillow"
where uv >nul 2>nul
if errorlevel 1 (
    "%PY%" -m pip install %PKGS%
    if errorlevel 1 (
        "%PY%" -m ensurepip --upgrade
        "%PY%" -m pip install %PKGS%
    )
) else (
    uv pip install --link-mode=copy --python "%PY%" %PKGS%
)
if errorlevel 1 (
    echo.
    echo [ERROR] Installation failed for %ENV%
    echo         Copy the lines above when reporting this.
    goto :eof
)

echo [4/4] Verifying...
"%PY%" "%~dp0_verify_env.py"
if errorlevel 1 (
    echo.
    echo [ERROR] Something is still wrong in %ENV%
)
goto :eof
