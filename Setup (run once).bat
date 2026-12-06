@echo off
setlocal
cd /d "%~dp0"

echo ============================================
echo  YouTube Highlight Clipper - Setup
echo ============================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found on your PATH.
    echo Install it from https://www.python.org/downloads/
    echo IMPORTANT: check "Add python.exe to PATH" during install,
    echo then run this setup script again.
    pause
    exit /b 1
)

echo Installing Python packages ^(this can take a few minutes^)...
python -m pip install --upgrade pip >nul
python -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo Something went wrong installing packages - see the error above.
    pause
    exit /b 1
)

echo.
where ffmpeg >nul 2>nul
if errorlevel 1 (
    echo ffmpeg was not found on your PATH.
    where winget >nul 2>nul
    if not errorlevel 1 (
        echo Attempting to install it with winget...
        winget install --id Gyan.FFmpeg -e
        echo.
        echo NOTE: you may need to close and reopen this window
        echo ^(or restart your PC^) for ffmpeg to be found afterward.
    ) else (
        echo Please install it manually: https://ffmpeg.org/download.html
    )
) else (
    echo ffmpeg is already installed.
)

echo.
echo ============================================
echo  Setup complete!
echo  Double-click "Launch Clipper.bat" to start.
echo ============================================
pause
