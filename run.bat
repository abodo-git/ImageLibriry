@echo off
setlocal
cd /d "%~dp0"
title Image Library

echo ============================================
echo    Image Library - Launch
echo ============================================
echo.

rem --- Locate uv ---
set "UV=uv"
where uv >nul 2>nul
if errorlevel 1 (
    if exist "%USERPROFILE%\.local\bin\uv.exe" (
        set "UV=%USERPROFILE%\.local\bin\uv.exe"
    ) else (
        echo [ERROR] uv is not installed.
        echo Install it from: https://docs.astral.sh/uv/
        echo.
        pause
        exit /b 1
    )
)

rem --- Install / verify dependencies ---
echo [1/2] Checking and installing dependencies...
"%UV%" sync
if errorlevel 1 (
    echo.
    echo [ERROR] Failed to install dependencies.
    echo Check your internet connection and make sure the app is not
    echo already running, then try again.
    echo.
    pause
    exit /b 1
)

rem --- Start the app ---
echo.
echo [2/2] Starting the app...
"%UV%" run python main.py
set "EXITCODE=%errorlevel%"

echo.
if not "%EXITCODE%"=="0" (
    echo [ERROR] The app exited with code %EXITCODE%.
) else (
    echo The app has been closed.
)
echo.
pause
endlocal

