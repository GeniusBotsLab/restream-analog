@echo off
setlocal
cd /d "%~dp0..\.."

python -m restream_router control restart all --config config\routes.json
endlocal
