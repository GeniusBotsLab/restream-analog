---
task: "Закрыть локальный RTMP relay от внешней сети"
status: done
created_at: "2026-12-03T18:02:00Z"
created_by: voice-agent
claimed_by: "cursor-worker"
started_at: "2026-12-03T18:04:34Z"
completed_at: "2026-12-03T18:06:47Z"
---

## Acceptance criteria

- MediaMTX принимает RTMP только на `127.0.0.1:1935`, а не на `0.0.0.0`.
- `start-relay.bat` корректно загружает переменные из `secrets.env` в Windows CMD.
- Проверено, что Windows Firewall не разрешает входящие подключения к TCP 1935 извне.
- В результате нет паролей, stream keys, токенов, приватных адресов или содержимого `secrets.env`.

## Result

MediaMTX RTMP binding was changed to 127.0.0.1:1935 and the relay was restarted. netstat confirms TCP 1935 now listens only on 127.0.0.1 with a local FFmpeg publisher connection; it is not listening on all interfaces. The active Windows Firewall policy contains no enabled inbound Allow rule for TCP 1935. start-relay.bat now loads secrets.env with a CMD for /f loop, and the local placeholder test mode started successfully without any external platform URL. No secrets were inspected or included.

