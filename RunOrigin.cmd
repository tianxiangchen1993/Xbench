@echo off
setlocal
call "%~dp0Origin-draw\RunOrigin.cmd" %*
exit /b %ERRORLEVEL%
