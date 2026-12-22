@echo off
setlocal EnableExtensions EnableDelayedExpansion
title TOPAS Multi-Phase GUI

REM ============================================================
REM TOPAS Multi-Phase GUI Launcher
REM
REM The interpreter is DISCOVERED, not hardcoded. An absolute path
REM to one machine's conda env made this launcher unusable on every
REM other machine. Requirement: Python 3.10 or newer, because
REM topas_multiphase_core.py uses @dataclass(slots=True).
REM Set TOPAS_GUI_PYTHON to override the search.
REM ============================================================

cd /d "%~dp0"

REM ------------------------------------------------------------
REM 1. Locate a usable Python environment
REM ------------------------------------------------------------
set "PYTHON_EXE="
set "ENV_DIR="
set "PYLIST=%TEMP%\_topas_gui_pylist.txt"
break > "%PYLIST%"

if defined TOPAS_GUI_PYTHON (
    if exist "%TOPAS_GUI_PYTHON%" >> "%PYLIST%" echo %TOPAS_GUI_PYTHON%
)

REM every environment conda itself knows about
for /f "usebackq tokens=1,*" %%A in (`conda env list 2^>nul`) do (
    set "FIRST=%%A"
    if not "!FIRST:~0,1!"=="#" (
        set "ENVP=%%B"
        set "ENVP=!ENVP:*  =!"
        set "ENVP=!ENVP: =!"
        if exist "!ENVP!\python.exe" >> "%PYLIST%" echo !ENVP!\python.exe
        if exist "%%A\python.exe" >> "%PYLIST%" echo %%A\python.exe
    )
)

REM common fixed locations, this user's profile first
for %%P in (
  "%USERPROFILE%\.conda\envs\topas_gui\python.exe"
  "%USERPROFILE%\anaconda3\envs\topas_gui\python.exe"
  "%USERPROFILE%\miniconda3\envs\topas_gui\python.exe"
  "D:\software\anaconda\envs\topas_gui\python.exe"
  "D:\software\anaconda3\envs\topas_gui\python.exe"
  "C:\ProgramData\anaconda3\envs\topas_gui\python.exe"
) do (
  if exist %%~P >> "%PYLIST%" echo %%~P
)

for /f "delims=" %%P in ('where python 2^>nul') do >> "%PYLIST%" echo %%P

REM first candidate that is >=3.10 and can import the GUI dependencies
for /f "usebackq delims=" %%P in ("%PYLIST%") do (
    if not defined PYTHON_EXE (
        "%%P" -c "import sys;sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1
        if not errorlevel 1 (
            "%%P" -c "import numpy,pandas,matplotlib,openpyxl" >nul 2>&1
            if not errorlevel 1 set "PYTHON_EXE=%%P"
        )
    )
)

REM fall back to any 3.10+ interpreter, dependencies are installed further down
if not defined PYTHON_EXE (
    for /f "usebackq delims=" %%P in ("%PYLIST%") do (
        if not defined PYTHON_EXE (
            "%%P" -c "import sys;sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1
            if not errorlevel 1 set "PYTHON_EXE=%%P"
        )
    )
)

if defined PYTHON_EXE for %%D in ("!PYTHON_EXE!") do set "ENV_DIR=%%~dpD"

REM Prevent packages in:
REM Per-user package directory.
REM from contaminating this Conda environment.
set "PYTHONNOUSERSITE=1"

REM Clear manually defined PYTHONPATH if present.
set "PYTHONPATH="

echo ============================================================
echo TOPAS Multi-Phase GUI
echo ============================================================
echo.
echo Environment:
echo   %ENV_DIR%
echo.
echo Python:
echo   %PYTHON_EXE%
echo.

REM ------------------------------------------------------------
REM 2. Check whether the dedicated Python environment exists
REM ------------------------------------------------------------
if not defined PYTHON_EXE (
    echo [ERROR] No Python 3.10 or newer was found on this machine.
    echo.
    echo topas_multiphase_core.py uses @dataclass^(slots=True^), which does not
    echo exist before Python 3.10, so older interpreters cannot even import it.
    echo.
    echo Create a usable environment once:
    echo     conda create -n topas_gui python=3.10 -y
    echo     conda activate topas_gui
    echo     pip install -r requirements_topas_gui.txt
    echo.
    echo Or set TOPAS_GUI_PYTHON to the interpreter you want to use.
    echo.
    echo Interpreters that were checked:
    type "%PYLIST%"
    echo.
    pause
    exit /b 1
)

REM ------------------------------------------------------------
REM 3. Display Python version and executable
REM ------------------------------------------------------------
"%PYTHON_EXE%" -s -c "import sys; print('[OK] Python version:', sys.version.split()[0]); print('[OK] Python executable:', sys.executable)"
if errorlevel 1 (
    echo.
    echo [ERROR] Failed to start Python from the topas_gui environment.
    pause
    exit /b 1
)

echo.

REM ------------------------------------------------------------
REM 4. Check core GUI dependencies
REM ------------------------------------------------------------
echo Checking GUI dependencies...

"%PYTHON_EXE%" -s -c "import numpy, pandas, matplotlib, openpyxl; from PySide6.QtCore import Qt; from PySide6.QtWidgets import QApplication; from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg; print('[OK] GUI dependencies available'); print('     NumPy:', numpy.__version__); print('     Pandas:', pandas.__version__); print('     Matplotlib:', matplotlib.__version__); print('     Matplotlib path:', matplotlib.__file__)"
if errorlevel 1 (
    echo.
    echo [WARNING] One or more GUI dependencies are missing or incompatible.
    echo.

    if exist "requirements_topas_gui.txt" (
        echo Installing packages from requirements_topas_gui.txt...
        "%PYTHON_EXE%" -s -m pip install --upgrade pip
        "%PYTHON_EXE%" -s -m pip install -r requirements_topas_gui.txt
    ) else (
        echo requirements_topas_gui.txt was not found.
        echo Installing known stable dependencies...
        "%PYTHON_EXE%" -s -m pip install --upgrade pip
        "%PYTHON_EXE%" -s -m pip install --no-cache-dir ^
            "numpy==1.26.4" ^
            "pandas==2.2.3" ^
            "matplotlib==3.8.4" ^
            PySide6 ^
            openpyxl
    )

    if errorlevel 1 (
        echo.
        echo [ERROR] GUI package installation failed.
        pause
        exit /b 1
    )

    echo.
    echo Re-checking GUI dependencies...

    "%PYTHON_EXE%" -s -c "import numpy, pandas, matplotlib, openpyxl; from PySide6.QtCore import Qt; from PySide6.QtWidgets import QApplication; from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg; print('[OK] GUI dependencies successfully installed')"

    if errorlevel 1 (
        echo.
        echo [ERROR] GUI dependencies are still not working.
        echo.
        echo Please copy the complete error message and check the Python environment.
        pause
        exit /b 1
    )
)

echo.

REM ------------------------------------------------------------
REM 5. Check OriginPro Python package
REM ------------------------------------------------------------
echo Checking OriginPro Python package...

"%PYTHON_EXE%" -s -c "import originpro as op; print('[OK] originpro package:', op.__file__); print('[OK] External Python mode:', bool(op.oext))"
if errorlevel 1 (
    echo.
    echo [WARNING] originpro package is not available.
    echo Installing originpro...
    echo.

    "%PYTHON_EXE%" -s -m pip install originpro

    if errorlevel 1 (
        echo.
        echo [WARNING] originpro installation failed.
        echo.
        echo The TOPAS GUI can still run, but the
        echo "Open & Plot in OriginPro" function will not work.
        echo.
        pause
    ) else (
        echo.
        echo Re-checking OriginPro package...
        "%PYTHON_EXE%" -s -c "import originpro as op; print('[OK] originpro installed'); print('[OK] External Python mode:', bool(op.oext))"
    )
)

echo.

REM ------------------------------------------------------------
REM 6. Check the main GUI script
REM ------------------------------------------------------------
if not exist "topas_multiphase_gui.py" (
    echo [ERROR] topas_multiphase_gui.py was not found.
    echo.
    echo Current folder:
    echo   %CD%
    echo.
    pause
    exit /b 1
)

if not exist "topas_multiphase_core.py" (
    echo [ERROR] topas_multiphase_core.py was not found.
    echo.
    pause
    exit /b 1
)

REM ------------------------------------------------------------
REM 7. Start the GUI
REM ------------------------------------------------------------
echo ============================================================
echo Starting TOPAS Multi-Phase GUI...
echo ============================================================
echo.

"%PYTHON_EXE%" -s "topas_multiphase_gui.py"

set "EXIT_CODE=%ERRORLEVEL%"

echo.

if not "%EXIT_CODE%"=="0" (
    echo ============================================================
    echo [ERROR] TOPAS GUI exited with code %EXIT_CODE%.
    echo ============================================================
    echo.
    echo Check:
    echo   %CD%\topas_gui_errors.log
    echo.
    pause
    exit /b %EXIT_CODE%
)

endlocal
exit /b 0