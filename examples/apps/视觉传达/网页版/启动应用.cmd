@echo off
cd /d "%~dp0"

set "JOLT=D:\JIAJOLOVEYUYAN\jolt.py"
if not exist "%JOLT%" set "JOLT=%~dp0..\..\jolt.py"
if not exist "%JOLT%" (
  echo Cannot find jolt.py. Edit JOLT= in this file.
  pause
  exit /b 1
)

rem If the server is already up, just open a window.
powershell -NoProfile -Command "if (Get-NetTCPConnection -State Listen -LocalPort 8766 -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }" >nul 2>nul
if not errorlevel 1 (
  start "" msedge --app=http://127.0.0.1:8766/ --window-size=1440,940
  exit /b 0
)

rem Start the server without a console window, then let it open the app window.
where pyw >nul 2>nul
if not errorlevel 1 (
  start "" /min pyw "%JOLT%" serve "." --port=8766 --open --exit-on-close
  exit /b 0
)
where py >nul 2>nul
if not errorlevel 1 (
  start "" /min py "%JOLT%" serve "." --port=8766 --open --exit-on-close
  exit /b 0
)
start "" /min pythonw "%JOLT%" serve "." --port=8766 --open --exit-on-close
exit /b 0
