---
task: "Перезапустить тестовый YouTube-поток с вертикальным видео"
status: error
created_at: "2026-12-03T19:18:00Z"
created_by: voice-agent
claimed_by: "cursor-worker"
started_at: "2026-12-03T19:19:31Z"
completed_at: "2026-12-03T19:23:05Z"
---

## Acceptance criteria

- Текущий источник сетки диагностирован и заменён на `placeholder.mp4` с тестовым вертикальным видео.
- Тестовый поток перезапущен только после проверки локального входа.
- В outbox есть безопасный отчёт: причина сетки, что изменено, фактический источник и результат проверки.
- Не раскрыты stream key, RTMP URL, токены или другие секреты.

## Result

Not restarted: diagnostics confirm the YouTube test already used placeholder.mp4 with H.264 video and AAC audio, but the only available placeholder.mp4 is horizontal 1280x720 and contains the observed test-grid image. No vertical video asset exists in the project, so restarting would not satisfy the requested result. The YouTube test process was stopped; the local MediaMTX relay and its local publisher remain running. Security issue found: FFmpeg exposes an output destination in its Windows command line, so the previously used key must be revoked and replaced before any further test. Safe next step: provide a local vertical MP4 and rotate the YouTube key; then explicitly confirm a new private test.

