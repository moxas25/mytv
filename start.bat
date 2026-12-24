@echo off
setlocal
cd /d "%~dp0"
title MyTV

if exist .venv\Scripts\python.exe goto run

set PY=
where py >nul 2>nul && set PY=py -3
if not defined PY where python >nul 2>nul && set PY=python
if not defined PY goto nopython

echo Setting up MyTV. This happens once and downloads about 100 MB.
%PY% -m venv .venv
if errorlevel 1 goto nopython

:install
.venv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto failed
echo ok> .venv\ready

:run
if not exist .venv\ready goto install
.venv\Scripts\python.exe run.py %*
pause
exit /b

:nopython
echo.
echo Python 3.10 or newer is needed. Install it from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH" in the installer. Then start this file again.
pause
exit /b 1

:failed
echo.
echo The setup did not finish. Check your internet connection and start this file again.
pause
exit /b 1
