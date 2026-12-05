@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"

rem Configuration comes from the process environment or an ignored secrets.env file.
rem INPUT_HOST defaults to the local relay; use a VPS host only when FFmpeg runs
rem separately from MediaMTX.
if exist "secrets.env" for /f "usebackq delims=" %%A in ("secrets.env") do call %%A
if "%INPUT_HOST%"=="" set "INPUT_HOST=127.0.0.1"
if "%INPUT_PORT%"=="" set "INPUT_PORT=1935"
if "%INPUT_MODE%"=="" set "INPUT_MODE=obs"
if "%LOCAL_TEST_ONLY%"=="" set "LOCAL_TEST_ONLY=0"
set "HORIZONTAL_INPUT=rtmp://%INPUT_HOST%:%INPUT_PORT%/live"
set "VERTICAL_INPUT=rtmp://%INPUT_HOST%:%INPUT_PORT%/live2"

if "%RTMP_PUBLISH_USER%"=="" goto :missing_secrets
if "%RTMP_PUBLISH_PASS%"=="" goto :missing_secrets
if /I "%LOCAL_TEST_ONLY%"=="1" goto :validate_runtime
if "%YOUTUBE_URL%"=="" goto :missing_secrets
if "%YOUTUBE_VERTICAL_URL%"=="" goto :missing_secrets
if "%TWITCH_URL%"=="" goto :missing_secrets
if "%KICK_URL%"=="" goto :missing_secrets
if "%FACEBOOK_URL%"=="" goto :missing_secrets

:validate_runtime
if not exist "bin\mediamtx\mediamtx.exe" goto :missing_binary
if not exist "bin\ffmpeg\ffmpeg.exe" goto :missing_binary
if /I not "%INPUT_MODE%"=="obs" if /I not "%INPUT_MODE%"=="placeholder" goto :invalid_input_mode
if /I "%INPUT_MODE%"=="placeholder" if not exist "placeholder.mp4" goto :missing_placeholder

echo Starting MediaMTX and relay input at %HORIZONTAL_INPUT% ...
start "MediaMTX local RTMP" /min powershell.exe -NoProfile -ExecutionPolicy Bypass -File "start-mediamtx.ps1"

rem Give the listener a moment to bind before FFmpeg connects.
ping 127.0.0.1 -n 3 >nul
if /I "%INPUT_MODE%"=="placeholder" goto :start_placeholder

echo INPUT_MODE=obs: waiting for OBS horizontal stream at %HORIZONTAL_INPUT% ...

rem The vertical process starts separately and waits for the configured vertical path.
rem It has a dedicated YouTube key so YouTube can identify it as a second, vertical live stream.
start "FFmpeg YouTube Vertical" /min "bin\ffmpeg\ffmpeg.exe" -hide_banner -nostdin -i "%VERTICAL_INPUT%" -map 0:v? -map 0:a? -c copy -f flv "%YOUTUBE_VERTICAL_URL%"
goto :start_fanout

:start_placeholder
echo INPUT_MODE=placeholder: looping placeholder.mp4 into MediaMTX at rtmp://localhost:1935/live ...
rem MediaMTX allows this one publisher only from localhost; external publishers
rem still require RTMP_PUBLISH_USER and RTMP_PUBLISH_PASS.
start "FFmpeg Placeholder Publisher" /min "bin\ffmpeg\ffmpeg.exe" -hide_banner -nostdin -stream_loop -1 -re -i "placeholder.mp4" -map 0:v:0 -map 0:a:0 -c:v libx264 -preset veryfast -pix_fmt yuv420p -g 60 -c:a aac -b:a 128k -f flv "rtmp://localhost:1935/live"
ping 127.0.0.1 -n 3 >nul
if /I "%LOCAL_TEST_ONLY%"=="1" goto :local_test_running

:start_fanout
rem One input is copied to all outputs: no second video encoding on the laptop.
rem onfail=ignore keeps remaining platforms alive if one output drops.
start "FFmpeg Platform Fanout" /wait "bin\ffmpeg\ffmpeg.exe" -hide_banner -nostdin -i "%HORIZONTAL_INPUT%" -map 0:v? -map 0:a? -c copy -f tee "[f=flv:onfail=ignore]%YOUTUBE_URL%|[f=flv:onfail=ignore]%TWITCH_URL%|[f=flv:onfail=ignore]%KICK_URL%|[f=flv:onfail=ignore]%FACEBOOK_URL%"

echo.
echo FFmpeg stopped. Close the MediaMTX window or run stop-relay.bat.
pause
exit /b 0

:local_test_running
echo LOCAL_TEST_ONLY=1: MediaMTX and the cyclic placeholder publisher are running.
echo No platform URL was used. Run stop-relay.bat to stop MediaMTX.
exit /b 0

:missing_secrets
echo ERROR: Missing environment values. Copy secrets.env.example to secrets.env and fill it locally.
echo Never send or commit stream keys, RTMP credentials, or secrets.env.
pause
exit /b 1

:missing_binary
echo ERROR: MediaMTX or FFmpeg is missing from the bin folder.
pause
exit /b 1

:missing_placeholder
echo ERROR: INPUT_MODE=placeholder requires placeholder.mp4 beside start-relay.bat.
pause
exit /b 1

:invalid_input_mode
echo ERROR: INPUT_MODE must be obs or placeholder.
pause
exit /b 1
