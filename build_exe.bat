@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Abomorad ColorForge - Build Windows EXE

echo ============================================================
echo  Abomorad ColorForge v1.0 - Build Windows EXE
echo ============================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] The local virtual environment was not found.
    echo         Run setup_windows.bat first, then build_exe.bat again.
    if /I not "%~1"=="--nopause" pause
    exit /b 1
)

set "VPY=.venv\Scripts\python.exe"

echo [1/2] Installing build dependencies ^(PyInstaller^) ...
"%VPY%" -m pip install --disable-pip-version-check --quiet -r requirements-build.txt
if errorlevel 1 goto :fail

echo [2/2] Building the standalone EXE ...
"%VPY%" tools\build_windows_exe.py
if errorlevel 1 goto :fail

echo.
echo ============================================================
echo  Build complete.
echo  EXE:      dist\ColorForge-v1.0.0-windows-x64.exe
echo  Checksum: dist\SHA256SUMS.txt
echo ============================================================
if /I not "%~1"=="--nopause" pause
exit /b 0

:fail
echo.
echo [ERROR] Build failed. Review the messages above.
if /I not "%~1"=="--nopause" pause
exit /b 1
