@echo off
setlocal
set "HERE=%~dp0"

set "PYEXE="
where py >nul 2>nul
if not errorlevel 1 set "PYEXE=py"

if not defined PYEXE (
    where python >nul 2>nul
    if not errorlevel 1 set "PYEXE=python"
)

if not defined PYEXE (
    if exist "%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe" (
        set "PYEXE=%USERPROFILE%\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe"
    )
)

if not defined PYEXE (
    echo Jolt: Python 3.8+ not found.
    pause
    exit /b 1
)

%PYEXE% "%HERE%jolt_setup.py" %*
if errorlevel 1 pause
