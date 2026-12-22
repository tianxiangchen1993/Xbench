@echo off
setlocal

cd /d "%~dp0"

set "SPEC=XAFS-Plotter.spec"
set "TARGET=dist\XAFS-Plotter\XAFS-Plotter.exe"

if /I "%~1"=="onefile" (
    set "SPEC=XAFS-Plotter-OneFile.spec"
    set "TARGET=dist\XAFS-Plotter-portable.exe"
) else if /I "%~1"=="onedir" (
    set "SPEC=XAFS-Plotter.spec"
    set "TARGET=dist\XAFS-Plotter\XAFS-Plotter.exe"
) else if not "%~1"=="" (
    echo Usage: package_app.bat [onedir^|onefile]
    exit /b 2
)

python -m PyInstaller --noconfirm --clean "%SPEC%"
if errorlevel 1 exit /b %errorlevel%

echo.
echo Packaged application:
echo %CD%\%TARGET%
