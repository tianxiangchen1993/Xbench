@echo off
cd /d "%~dp0"
where python >nul 2>&1 || (echo Install Python 3.10 or later and add it to PATH. & pause & exit /b 1)
if not exist .venv\Scripts\python.exe python -m venv .venv
if errorlevel 1 goto fail
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto fail
start "Electrochem Research Studio" .venv\Scripts\python.exe app.py
 timeout /t 3 /nobreak >nul
start "" http://127.0.0.1:8765
exit /b 0
:fail
echo Installation failed. Check Python and network access.
pause
