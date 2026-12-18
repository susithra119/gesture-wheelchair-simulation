@echo off
REM One-time setup. Needs Python 3.9-3.11 installed.
py -3.11 -m venv venv || py -3.10 -m venv venv || python -m venv venv
call venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
echo.
echo Setup done. Now run run_windows.bat (keep internet ON for the first run).
pause
