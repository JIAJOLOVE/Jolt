@echo off
rem Run a .jol file and keep the window open so you can read the output.
setlocal
call "%~dp0jolt.cmd" %*
set "RC=%errorlevel%"
echo.
if not "%JOLT_NOPAUSE%"=="1" pause
exit /b %RC%
