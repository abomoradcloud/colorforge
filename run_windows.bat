@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Abomorad ColorForge

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] The local virtual environment was not found.
    echo         Run setup_windows.bat first, then start run_windows.bat again.
    echo.
    pause
    exit /b 1
)

set "VPY=.venv\Scripts\python.exe"
set "VPYW=.venv\Scripts\pythonw.exe"

rem --check : verify the installation in this console window and exit.
if /I "%~1"=="--check" (
    "%VPY%" app.py --self-test
    exit /b %errorlevel%
)

rem Make sure the dependencies are importable before launching the windowless app.
"%VPY%" -c "import numpy, PIL, customtkinter, imageio_ffmpeg" >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Dependencies are missing or broken in .venv.
    echo         Run setup_windows.bat to repair the installation.
    echo.
    pause
    exit /b 1
)

if not exist "%VPYW%" set "VPYW=%VPY%"
start "" "%VPYW%" "app.py"
exit /b 0
