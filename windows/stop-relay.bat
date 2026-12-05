@echo off
taskkill /FI "WINDOWTITLE eq MediaMTX local RTMP" /T /F >nul 2>&1
taskkill /FI "WINDOWTITLE eq FFmpeg YouTube Vertical" /T /F >nul 2>&1
taskkill /FI "WINDOWTITLE eq FFmpeg Platform Fanout" /T /F >nul 2>&1
echo Requested stop for MediaMTX and both FFmpeg relay windows.
