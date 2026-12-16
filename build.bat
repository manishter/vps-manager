@echo off
title Build VPS Manager.exe
cd /d "%~dp0"
echo ============================================
echo   Building VPS Manager.exe
echo ============================================
echo.

where python >nul 2>&1
if errorlevel 1 (
  echo [!] Python not found. Install it from python.org and tick "Add to PATH".
  pause & exit /b 1
)

echo [1/3] Installing build tools (pywebview + pyinstaller)...
python -m pip install --upgrade pywebview pyinstaller
if errorlevel 1 (
  echo [!] Install failed - check your internet connection and try again.
  pause & exit /b 1
)

echo.
echo [2/3] Building the .exe (takes about a minute)...
python -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "VPS Manager" --icon "icon.ico" "VPS Manager.pyw"
if not exist "dist\VPS Manager.exe" (
  echo [!] Build failed - scroll up to see the error.
  pause & exit /b 1
)

echo.
echo [3/3] Adding Desktop and Start menu shortcuts...
powershell -NoProfile -Command ^
  "$exe=(Resolve-Path 'dist\VPS Manager.exe').Path; $sh=New-Object -ComObject WScript.Shell;" ^
  "foreach($d in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))){" ^
  "  $l=$sh.CreateShortcut(\"$d\VPS Manager.lnk\"); $l.TargetPath=$exe; $l.WorkingDirectory=(Split-Path $exe); $l.IconLocation=$exe; $l.Save() }"

rmdir /s /q build >nul 2>&1
del /q "VPS Manager.spec" >nul 2>&1

echo.
echo ============================================
echo   Done!  Your app:  %~dp0dist\VPS Manager.exe
echo   Shortcuts added to Desktop and Start menu.
echo ============================================
echo.
start "" "dist\VPS Manager.exe"
pause
