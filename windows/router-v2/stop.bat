@echo off
setlocal
cd /d "%~dp0..\.."

python -m restream_router control stop all --config config\routes.json

if exist state\router.pid (
    set /p ROUTER_PID=<state\router.pid
    if not "%ROUTER_PID%"=="" (
        echo Stopping router process from state\router.pid: %ROUTER_PID%
        taskkill /PID %ROUTER_PID% /T /F >nul 2>&1
    )
)

echo The PID fallback stops a router process if graceful control did not finish it.
endlocal
