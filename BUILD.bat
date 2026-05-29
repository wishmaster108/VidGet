@echo off
setlocal EnableDelayedExpansion
title VidGet - Build
color 0A

echo.
echo  ============================================
echo   VidGet v1.1 - Windows Build Script
echo  ============================================
echo.

python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [FAIL] Python not found. Install from https://python.org
    pause & exit /b 1
)
echo [OK] Python found

echo [1/3] Installing/upgrading all dependencies...
pip install --upgrade pyinstaller customtkinter yt-dlp pillow imageio-ffmpeg --quiet
echo [OK] Done

echo.
echo [2/3] Building EXE with PyInstaller (2-4 mins)...

pyinstaller ^
    --onedir ^
    --windowed ^
    --noconsole ^
    --name VidGet ^
    --hidden-import customtkinter ^
    --hidden-import PIL ^
    --hidden-import PIL.Image ^
    --hidden-import PIL.ImageTk ^
    --hidden-import yt_dlp ^
    --hidden-import imageio_ffmpeg ^
    --collect-all customtkinter ^
    --collect-all imageio_ffmpeg ^
    --clean ^
    main.py

if %errorlevel% neq 0 (
    echo [FAIL] Build failed. See errors above.
    pause & exit /b 1
)

if not exist "dist\VidGet.exe" (
    echo [FAIL] EXE not created!
    pause & exit /b 1
)

echo [OK] EXE built successfully!

:: ── Copy to Music folder ─────────────────────────────────────────────────
echo.
echo [3/3] Copying to Music folder...

set MUSIC_DIR=%USERPROFILE%\Music
if not exist "%MUSIC_DIR%" mkdir "%MUSIC_DIR%"
copy /Y "dist\VidGet.exe" "%MUSIC_DIR%\VidGet.exe" >nul

echo [OK] Copied to: %MUSIC_DIR%\VidGet.exe

:: ── Build Inno Setup installer ────────────────────────────────────────────
set ISCC=
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe
if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"  set ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe

if not "%ISCC%"=="" (
    echo.
    echo Building installer...
    if not exist "installer_output" mkdir installer_output
    "%ISCC%" installer.iss >nul 2>&1
    if %errorlevel% == 0 (
        for %%F in ("installer_output\*.exe") do (
            copy /Y "%%F" "%MUSIC_DIR%\" >nul
            echo [OK] Installer copied to: %MUSIC_DIR%\
        )
    )
)

echo.
echo  ============================================
echo   BUILD COMPLETE
echo  ============================================
echo.
echo   Standalone EXE  : %MUSIC_DIR%\VidGet.exe
for %%F in ("%MUSIC_DIR%\VidGet_Setup*.exe") do echo   Installer       : %%F
echo.
echo   Share the EXE or Installer with other Windows users.
echo   They do NOT need Python installed.
echo.
pause
