@echo off
title VidGet - Linux Build (via WSL)
color 0B

echo.
echo  ============================================
echo   VidGet - Linux AppImage Builder (WSL)
echo  ============================================
echo.

:: Check WSL
wsl --list --quiet >nul 2>&1
if %errorlevel% neq 0 (
    echo [FAIL] WSL not found.
    echo Install WSL: Run PowerShell as Admin and type: wsl --install
    pause & exit /b 1
)

echo [OK] WSL found. Starting Linux build...
echo      This will take 3-5 minutes on first run.
echo.

:: Convert Windows path to WSL path
set WIN_PATH=%~dp0
set WIN_PATH=%WIN_PATH:\=/%
set WIN_PATH=%WIN_PATH::=%
set WSL_PATH=/mnt/%WIN_PATH:~0,1%%WIN_PATH:~1%

:: Run build inside WSL
wsl bash -c "cd '%WSL_PATH%' && chmod +x build_linux.sh && bash build_linux.sh"

if %errorlevel% == 0 (
    echo.
    echo  ============================================
    echo   Linux AppImage ready!
    echo   File: VidGet-x86_64.AppImage
    echo  ============================================
    echo.
    echo   Send this file to any Linux user.
    echo   They just need to:
    echo     chmod +x VidGet-x86_64.AppImage
    echo     double-click or run: ./VidGet-x86_64.AppImage
    echo.
) else (
    echo.
    echo [FAIL] Build failed. Check errors above.
)
pause
