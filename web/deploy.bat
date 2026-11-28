@echo off
rem ============================================================
rem  deploy.bat - one-click deploy of the voice-changer web app
rem  to https://bs.leige.online (Cloudflare Workers, static assets)
rem
rem  Steps:
rem    1. Sync latest index.html + dsp.js into deploy\public
rem    2. Run wrangler deploy with the Cloudflare API token
rem
rem  Usage: double-click this file.
rem  Edit TOKENFILE / WRANGLER below if paths change.
rem ============================================================
setlocal
cd /d "%~dp0"

set "TOKENFILE=D:\cc\codex\ai-mirror\.cf-token"
set "WRANGLER=D:\cc\codex\ai-mirror\node_modules\wrangler\bin\wrangler.js"

if not exist "index.html" (
    echo [ERROR] index.html not found in %CD%
    pause
    exit /b 1
)
if not exist "dsp.js" (
    echo [ERROR] dsp.js not found in %CD%
    pause
    exit /b 1
)
if not exist "%TOKENFILE%" (
    echo [ERROR] Cloudflare API token file not found:
    echo         %TOKENFILE%
    echo Create it first with the "Edit Cloudflare Workers"
    echo token template, or edit TOKENFILE in this script.
    pause
    exit /b 1
)
if not exist "%WRANGLER%" (
    echo [ERROR] wrangler not found:
    echo         %WRANGLER%
    echo Install wrangler in the ai-mirror project,
    echo or edit WRANGLER in this script.
    pause
    exit /b 1
)

echo [1/2] Syncing web files to deploy\public ...
if not exist "deploy\public" mkdir "deploy\public"
copy /Y "index.html" "deploy\public\index.html" >nul
if errorlevel 1 goto :fail
copy /Y "dsp.js" "deploy\public\dsp.js" >nul
if errorlevel 1 goto :fail

echo [2/2] Deploying to Cloudflare (bs.leige.online) ...
set "CLOUDFLARE_API_TOKEN="
for /f "usebackq delims=" %%T in ("%TOKENFILE%") do set "CLOUDFLARE_API_TOKEN=%%T"
if "%CLOUDFLARE_API_TOKEN:~39,1%"=="" goto :badtoken

pushd "deploy"
node "%WRANGLER%" deploy
set "RC=%ERRORLEVEL%"
popd
if not "%RC%"=="0" goto :fail

echo.
echo Deploy finished. Verify: https://bs.leige.online
pause
exit /b 0

:badtoken
echo.
echo [ERROR] Cloudflare API token looks empty or too short.
echo Check the file: %TOKENFILE%
pause
exit /b 1

:fail
echo.
echo [ERROR] Deploy failed. See messages above.
pause
exit /b 1
