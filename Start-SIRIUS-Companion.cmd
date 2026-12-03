@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3.13 -m venv .venv
  if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -c "import fastapi, uvicorn, webview, pystray, comtypes, winrt.windows.media.ocr" >nul 2>nul
if errorlevel 1 (
  ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements-app.txt -r requirements-companion.txt
  if errorlevel 1 goto failed
)
".venv\Scripts\python.exe" -B -m app.companion %*
if errorlevel 1 goto failed
exit /b 0
:failed
echo The companion could not start. Run Start-SIRIUS.cmd for the browser dashboard.
pause
exit /b 1
