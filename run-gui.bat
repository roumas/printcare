@echo off
rem Launch the desktop interface with the project's virtual environment.
rem Double-clicking this file must not open a console window, hence pythonw.
cd /d "%~dp0"

if not exist ".venv\Scripts\pythonw.exe" (
    echo The virtual environment is missing.
    echo Run: python -m venv .venv ^&^& .venv\Scripts\pip install -e ".[gui]"
    pause
    exit /b 1
)

start "" ".venv\Scripts\pythonw.exe" -m prnreset.ui.app
