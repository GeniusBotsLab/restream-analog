---
task: "Подготовить инструкцию для ручного ввода YouTube RTMP-данных"
status: done
created_at: "2026-12-03T18:29:45Z"
completed_at: "2026-12-03T18:29:45Z"
---

## Result

1. On the partner machine, open `C:\estream-analog\secrets.env` in Notepad. Do not edit `secrets.env.example`.
2. Create a new stream key in YouTube Studio before continuing, because a previous key was exposed outside the local file.
3. Add the complete destination only to this local ignored file using the existing setting format. Keep the actual value private:

```bat
set "YOUTUBE_URL=rtmp://YOUTUBE_SERVER/APP/YOUR_PRIVATE_STREAM_KEY"
```

4. Leave the other platform URL variables empty unless they are separately configured for a deliberate test. Do not paste a URL or key into Git, the task board, chat, screenshots, logs, or command history.
5. Save the file, confirm it remains named `secrets.env`, then request a private test. Do not run the existing multi-platform start script for a YouTube-only test unless its other required destinations have been deliberately configured.
