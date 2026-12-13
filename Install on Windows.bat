@echo off
rem ================================================================
rem   GrabHawk for WINDOWS
rem   Double-click this file. It sets everything up and installs GrabHawk.
rem   On a Mac use "Install on Mac.command", on Linux "Install on Linux.sh".
rem ================================================================
setlocal
cd /d "%~dp0"
title GrabHawk for Windows - installing
color 0F
echo.
echo   ==================================================
echo      GrabHawk for Windows
echo      Download, convert, subtitles and clips
echo   ==================================================
echo.
echo   This takes about 5 to 15 minutes the first time.
echo   Keep this window open. You can use your computer meanwhile.
echo.

rem ---- 1. Python (the Microsoft Store "python" shortcut does not count)
set PY=
py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>nul && set "PY=python"
if not defined PY (
  echo   [1/4] Python is not on this computer yet. Installing it now...
  winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
  echo.
  echo   Python is installed. Double-click "Install on Windows" once more to carry on.
  echo   If it still says Python is missing, restart the computer once.
  echo.
  pause
  exit /b 0
)
echo   [1/4] Python is ready.

rem ---- 2. Inno Setup (makes the installer with Start menu and desktop shortcuts)
set "ISCC="
for %%P in ("%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe" "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe") do if exist "%%~P" set "ISCC=%%~P"
if not defined ISCC (
  echo   [2/4] Getting the installer maker ^(Inno Setup^)...
  winget install -e --id JRSoftware.InnoSetup --accept-package-agreements --accept-source-agreements >nul
  for %%P in ("%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" "%ProgramFiles%\Inno Setup 6\ISCC.exe" "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe") do if exist "%%~P" set "ISCC=%%~P"
)
if defined ISCC (echo   [2/4] Installer maker is ready.) else (echo   [2/4] No installer maker, so GrabHawk will run from its folder instead.)

rem ---- 3. Build (recipe: packaging\GrabHawk.spec)
echo   [3/4] Getting GrabHawk's parts. This is the long step...
%PY% -m pip install -U --disable-pip-version-check -q -r requirements.txt pyinstaller
if errorlevel 1 goto :fail
echo   [3/4] Putting GrabHawk together...
%PY% packaging\stamp_build.py
%PY% -m PyInstaller --noconfirm --clean --log-level WARN packaging\GrabHawk.spec
if errorlevel 1 goto :fail

rem ---- 4. Package and install
echo   [4/4] Making the installer...
if not exist release mkdir release
powershell -NoProfile -Command "Compress-Archive -Path 'dist\GrabHawk\*' -DestinationPath 'release\GrabHawk-Windows-Portable.zip' -Force"
if defined ISCC "%ISCC%" /Q packaging\GrabHawk.iss

echo.
echo   ==================================================
echo      Done. GrabHawk is ready.
echo   ==================================================
echo.
if exist "release\GrabHawk-Setup.exe" (
  echo   The installer opens now. Press Next a few times and GrabHawk
  echo   gets a Start menu and desktop shortcut, and updates itself later.
  echo.
  echo   To give GrabHawk to a friend, send them release\GrabHawk-Setup.exe
  start "" "%~dp0release\GrabHawk-Setup.exe"
) else (
  echo   Opening GrabHawk now. Next time, open dist\GrabHawk\GrabHawk.exe
  start "" "%~dp0dist\GrabHawk\GrabHawk.exe"
)
echo.
echo   If Windows says "Windows protected your PC": More info, then Run anyway.
echo.
pause
exit /b 0

:fail
echo.
echo   Something went wrong. Check the internet connection and double-click
echo   "Install on Windows" again. If it fails again, send a screenshot of this window.
echo.
pause
exit /b 1
