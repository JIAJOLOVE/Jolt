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

rem 配置窗口也是 GUI，同样不要黑窗口
if /i "%PYEXE%"=="py" (
    where pyw >nul 2>nul && set "PYEXE=pyw"
) else (
    for %%I in ("%PYEXE%") do if exist "%%~dpIpythonw.exe" set "PYEXE=%%~dpIpythonw.exe"
)

start "" %PYEXE% "%HERE%jolt_setup.py" %*
