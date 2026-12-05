# Restream Router for Windows

## Requirements

- Python 3.10 or newer available as `python`
- `ffmpeg.exe` in `windows\bin\ffmpeg.exe`
- `mediamtx.exe` in `windows\bin\mediamtx.exe`

## Initial setup

From the repository root, copy the Windows route example:

```bat
copy config\routes.windows.example.json config\routes.json
```

Create `config\secrets.env` from the supplied secrets example if present, then fill it with environment variable values required by enabled inputs and outputs. Do not commit this file.

## Run

Double-click `start.bat` in this directory. It starts the router without a visible console and opens the panel after a short delay.

- `stop.bat` — stop all streams and terminate the saved router PID if needed
- `restart.bat` — restart all streams
- `panel.bat` — open the local panel
- `status.bat` — show router status
