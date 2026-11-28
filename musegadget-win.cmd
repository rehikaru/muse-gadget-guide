@echo off
rem Muse gadget (Windows). Examples: musegadget-win.cmd doctor / info / ble-check / pair / send "text"
setlocal
cd /d "%~dp0"
"%~dp0.venv\Scripts\python.exe" -X utf8 -m gadget.cli %*
exit /b %ERRORLEVEL%
