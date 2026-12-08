@echo off
setlocal
cd /d "%~dp0"
python setup_app.py --update
pause
