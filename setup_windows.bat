@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Abomorad ColorForge - Setup

set "WITH_DEV="
if /I "%~1"=="--dev" set "WITH_DEV=1"

echo ============================================================
echo  Abomorad ColorForge v1.0 - Windows setup
echo  Crafted by Ahmed Wael (Abomorad) - AhmedMediaWorkx
echo  https://ahmedmediaworkx.me
echo ============================================================
echo.

rem --- Locate Python 3.11+ ----------------------------------------------------
set "PY_CMD="
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3"
if not defined PY_CMD (
    python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
    if not errorlevel 1 set "PY_CMD=python"
)
if not defined PY_CMD (
    echo [ERROR] Python 3.11 or newer was not found.
    echo         Install 64-bit Python from https://www.python.org/downloads/ and enable "Add python.exe to PATH".
    echo.
    pause
    exit /b 1
)
echo Using Python: %PY_CMD%
%PY_CMD% --version

rem --- Create / reuse the virtual environment ---------------------------------
if exist ".venv\Scripts\python.exe" (
    echo [1/3] Existing virtual environment found in .venv
) else (
    echo [1/3] Creating virtual environment in .venv ...
    %PY_CMD% -m venv .venv
    if errorlevel 1 goto :fail
)

set "VPY=.venv\Scripts\python.exe"

rem --- Install dependencies ---------------------------------------------------
echo [2/3] Installing dependencies ^(this can take a few minutes^) ...
"%VPY%" -m pip install --disable-pip-version-check --quiet --upgrade pip
"%VPY%" -m pip install --disable-pip-version-check --quiet -r requirements.txt
if errorlevel 1 goto :fail
if defined WITH_DEV (
    echo       Installing test dependencies ^(--dev^) ...
    "%VPY%" -m pip install --disable-pip-version-check --quiet -r requirements-dev.txt
    if errorlevel 1 goto :fail
)

rem --- Verify -----------------------------------------------------------------
echo [3/3] Verifying the installation ...
"%VPY%" app.py --self-test
if errorlevel 1 goto :fail

echo.
echo ============================================================
echo  Setup complete.
echo  Start the app with:   run_windows.bat
echo  Build the Windows EXE: build_exe.bat  (output: dist\)
if defined WITH_DEV echo  Run the tests with:   .venv\Scripts\python.exe -m pytest
echo ============================================================
exit /b 0

:fail
echo.
echo [ERROR] Setup failed. Review the messages above and run setup_windows.bat again.
echo.
pause
exit /b 1
