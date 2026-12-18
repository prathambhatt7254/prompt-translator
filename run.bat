@echo off
cd /d "%~dp0"
if not exist .venv (
  echo First run: run setup first. See README.md step 3.
  pause
  exit /b 1
)
call .venv\Scripts\activate.bat
python app.py
pause
