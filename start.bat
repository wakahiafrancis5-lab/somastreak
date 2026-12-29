@echo off
setlocal
title SomaStreak - close this window to stop
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" goto nosetup

rem After an update there may be new packages to install.
".venv\Scripts\python.exe" -c "import django, daphne, channels, pywebpush, pypdf, fontTools, olefile" >nul 2>&1
if errorlevel 1 ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto failed
".venv\Scripts\python.exe" manage.py migrate -v 0
if errorlevel 1 goto failed

echo.
echo  SomaStreak:  http://localhost:8000
echo  Admin:       log in with your reg number, then open Control room
echo.
echo  The browser opens by itself. Keep this window open.
echo  To stop, press Ctrl+C or close the window.
echo.
start "" /min cmd /c "timeout /t 4 /nobreak >nul & start http://localhost:8000"
".venv\Scripts\python.exe" manage.py runserver 8000
if errorlevel 1 goto failed
exit /b 0

:nosetup
echo.
echo  Run setup.bat first, then come back here.
echo.
pause
exit /b 1

:failed
echo.
echo  It stopped. The error is just above this line.
echo  If it says the port is in use, SomaStreak is probably already open in another window.
echo.
pause
exit /b 1
