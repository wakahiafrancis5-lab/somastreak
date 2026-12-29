@echo off
setlocal
title SomaStreak setup
cd /d "%~dp0"
echo.
echo  === SomaStreak setup ===
echo.

if not exist manage.py goto nofiles
if exist ".venv\Scripts\python.exe" goto install

set "PY="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 set "PY=py -3"
if defined PY goto makevenv
python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
if not errorlevel 1 set "PY=python"
if not defined PY goto nopython

:makevenv
echo [1/4] Creating a private Python environment...
%PY% -m venv .venv
if errorlevel 1 goto failed

:install
echo [2/4] Installing packages. This needs internet...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 goto failed

echo [3/4] Setting up the database...
".venv\Scripts\python.exe" manage.py migrate -v 0
if errorlevel 1 goto failed

echo [4/4] Admin: log in on the front page with your reg number and password.

:done
if exist "%ProgramFiles%\LibreOffice\program\soffice.exe" goto finish
echo.
echo  Optional: LibreOffice (free, about 350 MB) lets the site turn PowerPoint
echo  and Word into PDF on this computer. The online version has it built in.
choice /c YN /m " Install it now"
if errorlevel 2 goto finish
winget install -e --id TheDocumentFoundation.LibreOffice --accept-package-agreements --accept-source-agreements
if errorlevel 1 echo  That didn't work. Get it from https://www.libreoffice.org/download/

:finish
echo.
echo  All done. Now double-click start.bat
echo.
pause
exit /b 0

:nofiles
echo  Can't find the project files. Extract the whole zip first,
echo  then run setup.bat from inside the extracted folder.
echo.
pause
exit /b 1

:nopython
echo  Python 3.10 or newer was not found.
echo  Get it from https://www.python.org/downloads/
echo  Tick "Add python.exe to PATH" in the installer, then run setup.bat again.
echo.
pause
exit /b 1

:failed
echo.
echo  Setup stopped. The error is just above this line.
echo  Check your internet, then run setup.bat again.
echo.
pause
exit /b 1
