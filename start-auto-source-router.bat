@echo off
cd /d "%~dp0"
echo Auto source router: OBS has priority; test clips are used when OBS is offline.
echo Press Ctrl+C to stop automatic switching.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "auto-source-router.ps1" -Action watch
