@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" "desktop.py"
) else (
    echo Use the portable Windows release or install requirements first.
    pause
)
