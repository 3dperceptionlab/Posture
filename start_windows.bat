@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
    py -3 recorder.py %*
    if errorlevel 1 pause
    exit /b
)
where python >nul 2>nul
if not errorlevel 1 (
    python recorder.py %*
    if errorlevel 1 pause
    exit /b
)
echo Python 3.10 or newer is required. Install Python and enable the Python launcher or PATH option.
echo Then run start_windows.bat again.
pause
exit /b 1
