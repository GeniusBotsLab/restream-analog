@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"

rem Replace every placeholder below before starting a real relay.
rem Keep this file private after adding real stream keys. Do not commit it.
set "YOUTUBE_URL=rtmp://a.rtmp.youtube.com/live2/YOUR_YOUTUBE_KEY"
set "YOUTUBE_VERTICAL_URL=rtmp://a.rtmp.youtube.com/live2/YOUR_YOUTUBE_VERTICAL_KEY"
set "TWITCH_URL=rtmp://live.twitch.tv/app/YOUR_TWITCH_KEY"
set "KICK_URL=rtmps://fa723fc1b171.global-contribute.live-video.net:443/app/YOUR_KICK_KEY"
rem Create a Facebook Live Producer event and copy its Server URL and Stream Key.
set "FACEBOOK_URL=YOUR_FACEBOOK_RTMP_URL/YOUR_FACEBOOK_KEY"

echo %YOUTUBE_URL% | findstr /C:"YOUR_" >nul && goto :missing_keys
echo %YOUTUBE_VERTICAL_URL% | findstr /C:"YOUR_" >nul && goto :missing_keys
echo %TWITCH_URL% | findstr /C:"YOUR_" >nul && goto :missing_keys
echo %KICK_URL% | findstr /C:"YOUR_" >nul && goto :missing_keys
echo %FACEBOOK_URL% | findstr /C:"YOUR_" >nul && goto :missing_keys

if not exist "bin\mediamtx\mediamtx.exe" goto :missing_binary
if not exist "bin\ffmpeg\ffmpeg.exe" goto :missing_binary

echo Starting MediaMTX on rtmp://127.0.0.1:1935/live and /live2 ...
start "MediaMTX local RTMP" /min "bin\mediamtx\mediamtx.exe" "mediamtx.yml"

rem Give the local listener a moment to bind before FFmpeg connects.
timeout /t 2 /nobreak >nul
echo Waiting for OBS horizontal stream at rtmp://127.0.0.1:1935/live ...

rem The vertical process starts separately and waits for rtmp://127.0.0.1:1935/live2.
rem It has a dedicated YouTube key so YouTube can identify it as a second, vertical live stream.
start "FFmpeg YouTube Vertical" /min "bin\ffmpeg\ffmpeg.exe" -hide_banner -nostdin -i "rtmp://127.0.0.1:1935/live2" -map 0:v? -map 0:a? -c copy -f flv "%YOUTUBE_VERTICAL_URL%"

rem One input is copied to all outputs: no second video encoding on the laptop.
rem onfail=ignore keeps remaining platforms alive if one output drops.
"bin\ffmpeg\ffmpeg.exe" -hide_banner -nostdin -i "rtmp://127.0.0.1:1935/live" -map 0:v? -map 0:a? -c copy -f tee "[f=flv:onfail=ignore]%YOUTUBE_URL%|[f=flv:onfail=ignore]%TWITCH_URL%|[f=flv:onfail=ignore]%KICK_URL%|[f=flv:onfail=ignore]%FACEBOOK_URL%"

echo.
echo FFmpeg stopped. Close the MediaMTX window or run stop-relay.bat.
pause
exit /b 0

:missing_keys
echo ERROR: Replace ALL YOUR_* placeholders in this file before starting.
echo Never send stream keys in chat and never commit this edited file to Git.
pause
exit /b 1

:missing_binary
echo ERROR: MediaMTX or FFmpeg is missing from the bin folder.
pause
exit /b 1
