@echo off
rem ============================================================
rem  start.bat - one-click launcher for the voice-changer web app
rem  Serves the repo root with a local HTTP server and opens the
rem  /web/ page in the default browser.
rem  Usage: double-click this file. Press Ctrl+C to stop.
rem ============================================================
setlocal
cd /d "%~dp0.."

set PORT=8000

where uv >nul 2>nul
if errorlevel 1 (
    echo [ERROR] uv not found in PATH.
    echo Install uv first, or replace the uv command below with your own python.
    pause
    exit /b 1
)

echo Serving %CD%
echo URL:  http://localhost:%PORT%/web/
echo Close this window or press Ctrl+C to stop the server.

rem Open browser after ~1s delay so the server is already up
start "" /b cmd /c "ping -n 2 127.0.0.1 >nul && start http://localhost:%PORT%/web/"

uv run --no-project python -m http.server %PORT%

echo.
echo Server stopped.
pause
endlocal
