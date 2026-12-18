@echo off
cd /d "%~dp0"
if not exist .venv (
  echo Setup not done yet. See README.md.
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat
python hotkey_app.py
pause
