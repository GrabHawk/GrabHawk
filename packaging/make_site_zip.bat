@echo off
rem Windows, for the website only: makes website\downloads\GrabHawk.zip and its checksum.
cd /d "%~dp0.."
set OUT=website\downloads\GrabHawk.zip

if not exist website\downloads mkdir website\downloads
if exist "%OUT%" del "%OUT%"
if exist _pkg rmdir /s /q _pkg
mkdir "_pkg\GrabHawk"

rem the files in the main folder, then the app, its docs and its build recipes, without Python caches
for %%F in (README.md LICENSE requirements.txt pyproject.toml "Install on Windows.bat" "Install on Mac.command" "Install on Linux.sh") do copy /y "%%~F" "_pkg\GrabHawk\" >nul
for %%D in (app docs packaging) do robocopy "%%D" "_pkg\GrabHawk\%%D" /e /xd __pycache__ /xf build_info.json /njh /njs /nfl /ndl >nul

powershell -NoProfile -Command "Compress-Archive -Path '_pkg\GrabHawk' -DestinationPath '%OUT%' -Force"
powershell -NoProfile -Command "$h=(Get-FileHash '%OUT%' -Algorithm SHA256).Hash.ToLower(); Set-Content -Path 'website\checksums.txt' -Value ($h + '  GrabHawk.zip') -Encoding ascii"
rmdir /s /q _pkg

echo.
echo Done. The download file is: %OUT%
echo The SHA-256 checksum was saved to website\checksums.txt
echo Now upload the whole website folder to Netlify again.
pause
