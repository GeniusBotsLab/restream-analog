@echo off
setlocal
cd /d "%~dp0..\.."

python -m restream_router status --config config\routes.json
pause
endlocal
