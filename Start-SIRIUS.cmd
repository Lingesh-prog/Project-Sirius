@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3.13 -m venv .venv
  if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -c "import fastapi, uvicorn" >nul 2>nul
if errorlevel 1 (
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements-app.txt
  if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -B -m app.application --open
if errorlevel 1 goto failed
exit /b 0
:failed
echo SIRIUS could not start. Review the messages above, then run Setup-SIRIUS.ps1 if needed.
pause
exit /b 1
