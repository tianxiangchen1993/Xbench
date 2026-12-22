@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0"
set "REPORT=%~dp0_python_probe.txt"
> "%REPORT%" echo PYTHON PROBE
>> "%REPORT%" echo USERPROFILE=%USERPROFILE%
>> "%REPORT%" echo.

echo Probing Python interpreters, please wait...
echo.

REM ---- collect candidates into a temp list ----
set "LIST=%TEMP%\_pyprobe_list.txt"
break > "%LIST%"

for %%P in (
  "%USERPROFILE%\.conda\envs\topas_gui\python.exe"
  "%USERPROFILE%\anaconda3\python.exe"
  "%USERPROFILE%\miniconda3\python.exe"
  "%USERPROFILE%\Anaconda3\python.exe"
  "%USERPROFILE%\Miniconda3\python.exe"
  "C:\ProgramData\anaconda3\python.exe"
  "C:\ProgramData\miniconda3\python.exe"
  "D:\software\anaconda3\python.exe"
  "D:\software\miniconda3\python.exe"
  "D:\software\python\python.exe"
) do (
  if exist %%~P >> "%LIST%" echo %%~P
)

for /d %%D in ("%USERPROFILE%\.conda\envs\*") do (
  if exist "%%~fD\python.exe" >> "%LIST%" echo %%~fD\python.exe
)
for /d %%D in ("%USERPROFILE%\anaconda3\envs\*") do (
  if exist "%%~fD\python.exe" >> "%LIST%" echo %%~fD\python.exe
)
for /d %%D in ("%USERPROFILE%\miniconda3\envs\*") do (
  if exist "%%~fD\python.exe" >> "%LIST%" echo %%~fD\python.exe
)
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
  if exist "%%~fD\python.exe" >> "%LIST%" echo %%~fD\python.exe
)
for /d %%D in ("C:\Python3*") do (
  if exist "%%~fD\python.exe" >> "%LIST%" echo %%~fD\python.exe
)
REM Origin's own embedded Python
for /d %%D in ("D:\software\originlab\Python*") do (
  if exist "%%~fD\python.exe" >> "%LIST%" echo %%~fD\python.exe
)
for /d %%D in ("D:\software\originlab\*\Python*") do (
  if exist "%%~fD\python.exe" >> "%LIST%" echo %%~fD\python.exe
)
for /f "delims=" %%P in ('where python 2^>nul') do >> "%LIST%" echo %%P
for /f "delims=" %%P in ('where python3 2^>nul') do >> "%LIST%" echo %%P

REM ---- test each candidate ----
>> "%REPORT%" echo === CANDIDATES ===
for /f "usebackq delims=" %%P in ("%LIST%") do (
    >> "%REPORT%" echo.
    >> "%REPORT%" echo PATH: %%P
    "%%P" -c "import sys;print('  version:',sys.version.split()[0]);print('  exe:',sys.executable)" >> "%REPORT%" 2>&1
    "%%P" -c "import numpy,pandas;print('  numpy',numpy.__version__,'pandas',pandas.__version__)" >> "%REPORT%" 2>&1
    "%%P" -c "import originpro;print('  ORIGINPRO OK',originpro.__file__)" >> "%REPORT%" 2>&1
)

>> "%REPORT%" echo.
>> "%REPORT%" echo === ORIGIN INSTALL ===
if exist "D:\software\originlab" (
  dir /b /ad "D:\software\originlab" >> "%REPORT%" 2>&1
) else (
  >> "%REPORT%" echo D:\software\originlab not found
)

>> "%REPORT%" echo.
>> "%REPORT%" echo === ORIGIN USER FILES TEMPLATES ===
if exist "%USERPROFILE%\Documents\OriginLab" (
  dir /b /s "%USERPROFILE%\Documents\OriginLab\*.otpu" >> "%REPORT%" 2>&1
) else (
  >> "%REPORT%" echo %USERPROFILE%\Documents\OriginLab not found
)

echo Done. Report written to:
echo   %REPORT%
echo.
type "%REPORT%"
echo.
pause
endlocal
