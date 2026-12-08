@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto setup
if not exist "bin\ffmpeg.exe" goto setup
goto launch
:setup
python setup_app.py
if errorlevel 1 goto failed
:launch
".venv\Scripts\python.exe" app.py --open
if errorlevel 1 goto failed
exit /b 0
:failed
echo.
echo ClipShelf could not start. See the message above.
pause
