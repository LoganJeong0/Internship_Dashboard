@echo off
rem Double-click to start. The virtual environment lives outside OneDrive so it isn't synced.
cd /d "%~dp0"
set "VENV=%LOCALAPPDATA%\InternshipDashboard\venv"
if not exist "%VENV%\Scripts\python.exe" (
  echo First run: setting up, this takes a minute...
  python -m venv "%VENV%" || goto :fail
)
"%VENV%\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt || goto :fail
"%VENV%\Scripts\python.exe" get_tectonic.py
set "OPEN_BROWSER=1" & rem app.py opens the page once it is ready
"%VENV%\Scripts\python.exe" app.py
goto :eof
:fail
echo.
echo Setup failed. See the message above.
pause
