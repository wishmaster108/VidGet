@echo off
title VidGet - Setup
echo ============================================
echo  VidGet - Universal Video Downloader Setup
echo ============================================
echo.

:: Check Python
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Python is not installed!
    echo Please install Python 3.10+ from https://python.org
    echo Make sure to check "Add Python to PATH" during install.
    pause
    exit /b 1
)

echo [OK] Python found
echo.
echo Installing dependencies...
pip install --upgrade customtkinter yt-dlp pillow
echo.
echo ============================================
echo  Dependencies installed! Launching VidGet...
echo ============================================
echo.
python main.py
