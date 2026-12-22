@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"

echo ============================================================
echo  example  -^>  OriginPro
echo ============================================================
echo.

set "PYEXE="
set "LIST=%TEMP%\_example_pylist.txt"
break > "%LIST%"

REM ---- every conda env conda itself knows about ----
for /f "usebackq tokens=1,*" %%A in (`conda env list 2^>nul`) do (
    set "LINE=%%A"
    if not "!LINE:~0,1!"=="#" (
        set "ENVPATH=%%B"
        set "ENVPATH=!ENVPATH:*  =!"
        set "ENVPATH=!ENVPATH: =!"
        if exist "!ENVPATH!\python.exe" >> "%LIST%" echo !ENVPATH!\python.exe
        if exist "%%A\python.exe" >> "%LIST%" echo %%A\python.exe
    )
)

REM ---- common fixed locations ----
for %%P in (
  "%USERPROFILE%\.conda\envs\topas_gui\python.exe"
  "%USERPROFILE%\anaconda3\envs\topas_gui\python.exe"
  "%USERPROFILE%\miniconda3\envs\topas_gui\python.exe"
  "D:\software\anaconda\envs\topas_gui\python.exe"
  "D:\software\anaconda3\envs\topas_gui\python.exe"
  "D:\software\miniconda3\envs\topas_gui\python.exe"
  "C:\ProgramData\anaconda3\envs\topas_gui\python.exe"
) do (
  if exist %%~P >> "%LIST%" echo %%~P
)

REM ---- pick the first one that is >=3.10 AND has originpro ----
for /f "usebackq delims=" %%P in ("%LIST%") do (
    if not defined PYEXE (
        "%%P" -c "import sys;sys.exit(0 if sys.version_info>=(3,10) else 1)" >nul 2>&1
        if not errorlevel 1 (
            "%%P" -c "import originpro,numpy,pandas,matplotlib" >nul 2>&1
            if not errorlevel 1 set "PYEXE=%%P"
        )
    )
)

if not defined PYEXE (
    echo [ERROR] No suitable Python found.
    echo.
    echo This tool needs Python 3.10 or newer, because topas_multiphase_core.py
    echo uses @dataclass^(slots=True^), which does not exist before 3.10.
    echo Your py37 environment cannot import it at all.
    echo.
    echo Create a usable environment once:
    echo.
    echo     conda create -n topas_gui python=3.10 -y
    echo     conda activate topas_gui
    echo     pip install originpro numpy pandas matplotlib openpyxl
    echo.
    echo Then run this file again.
    echo.
    echo Interpreters that were checked:
    type "%LIST%"
    goto :end
)

echo Python: !PYEXE!
"!PYEXE!" -c "import sys,originpro;print('  python',sys.version.split()[0],' originpro',originpro.__version__)"
echo.
echo Building the Origin project ...
echo.
"!PYEXE!" -u run_example_origin.py
echo.
echo Exit code: %errorlevel%

:end
echo.
pause
endlocal
