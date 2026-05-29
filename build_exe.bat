@echo off
title VidGet - Build EXE
echo ============================================
echo  VidGet - Build Standalone EXE for Windows
echo ============================================
echo.

:: Install build tools
pip install pyinstaller

:: Build single-file EXE
pyinstaller ^
    --onefile ^
    --windowed ^
    --name "VidGet" ^
    --icon=assets\icon.ico ^
    --add-data "assets;assets" ^
    main.py

echo.
echo ============================================
echo  Build complete!  EXE is in: dist\VidGet.exe
echo ============================================
pause
