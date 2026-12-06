@echo off
cd /d "%~dp0"
echo Installing PyInstaller...
python -m pip install pyinstaller
echo.
echo Building "YouTube Highlight Clipper.exe" ...
python -m pyinstaller --onefile --windowed --name "YouTube Highlight Clipper" gui.py
echo.
echo ============================================
echo  Done! Find it in the "dist" folder.
echo  You can move that one .exe anywhere and pin
echo  it to your Start Menu / Taskbar.
echo.
echo  Note: ffmpeg and yt-dlp still need to be
echo  installed separately (run Setup first) -
echo  the .exe wraps the app logic, not those
echo  external tools.
echo ============================================
pause
