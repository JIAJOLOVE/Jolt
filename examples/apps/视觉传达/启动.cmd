@echo off
cd /d "%~dp0"

set "SCRIPT="
for %%f in ("*.jol") do set "SCRIPT=%%~nxf"
if not defined SCRIPT (
  echo No .jol file found here.
  pause
  exit /b 1
)

if exist "D:\JIAJOLOVEYUYAN\jolt.py" goto :use_source
if exist "%LOCALAPPDATA%\Jolt\Jolt.exe" goto :use_exe
goto :use_python

:use_source
where py >nul 2>nul
if errorlevel 1 (
  python "D:\JIAJOLOVEYUYAN\jolt.py" "%SCRIPT%" %*
) else (
  py "D:\JIAJOLOVEYUYAN\jolt.py" "%SCRIPT%" %*
)
goto :done

:use_exe
"%LOCALAPPDATA%\Jolt\Jolt.exe" "%SCRIPT%" %*
goto :done

:use_python
python "jolt.py" "%SCRIPT%" %*

:done
if errorlevel 1 (
  echo.
  echo Failed. See the message above.
  pause
)
