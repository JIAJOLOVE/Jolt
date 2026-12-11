@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  python "D:\JIAJOLOVEYUYAN\jolt.py" serve "." --port=8766 --open
) else (
  py "D:\JIAJOLOVEYUYAN\jolt.py" serve "." --port=8766 --open
)
if errorlevel 1 pause
