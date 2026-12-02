@echo off
taskkill /FI "WINDOWTITLE eq MediaMTX local RTMP" /T /F >nul 2>&1
echo Requested stop for the MediaMTX relay window.
