@echo off
title Hotel Management System
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo ERROR: Virtual environment not found.
    echo Please check the .venv folder.
    pause
    exit /b 1
)

echo ========================================
echo       HOTEL MANAGEMENT SYSTEM
echo ========================================
echo.
echo Starting Flask application...
echo.

".venv\Scripts\python.exe" app.py

echo.
echo Hotel Management System stopped.
pause
