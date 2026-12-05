@echo off
setlocal
cd /d "%~dp0..\.."

where pythonw >nul 2>&1
if %errorlevel% equ 0 (
    start "" pythonw -m restream_router run --config config\routes.json --env-file config\secrets.env
) else (
    powershell -NoProfile -WindowStyle Hidden -Command "Start-Process python -ArgumentList '-m','restream_router','run','--config','config\routes.json','--env-file','config\secrets.env' -WindowStyle Hidden"
)

timeout /t 3 /nobreak >nul
start "" http://127.0.0.1:8787
endlocal
