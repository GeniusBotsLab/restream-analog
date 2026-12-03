---
task: "Закрыть локальный RTMP relay от внешней сети"
status: done
created_at: "2026-12-03T18:06:47Z"
completed_at: "2026-12-03T18:06:47Z"
---

## Result

MediaMTX RTMP binding was changed to 127.0.0.1:1935 and the relay was restarted. netstat confirms TCP 1935 now listens only on 127.0.0.1 with a local FFmpeg publisher connection; it is not listening on all interfaces. The active Windows Firewall policy contains no enabled inbound Allow rule for TCP 1935. start-relay.bat now loads secrets.env with a CMD for /f loop, and the local placeholder test mode started successfully without any external platform URL. No secrets were inspected or included.
