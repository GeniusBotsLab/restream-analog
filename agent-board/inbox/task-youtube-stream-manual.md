---
task: "Настроить второй YouTube-стрим после локального ввода RTMP-данных"
status: error
created_at: "2026-12-03T18:22:00Z"
created_by: voice-agent
claimed_by: "cursor-worker"
started_at: "2026-12-03T18:29:45Z"
completed_at: "2026-12-03T18:29:45Z"
---

## Acceptance criteria

- RTMP URL и stream key остаются только в локальном игнорируемом `secrets.env` машины напарника.
- Второй FFmpeg публикует `placeholder.mp4` в YouTube RTMP.
- Текущий локальный relay на `127.0.0.1:1935` не изменён и не прерван.
- В outbox есть безопасный отчёт без RTMP URL, ключа и других секретов.

## Result

Not executed. The YouTube destination must first be entered manually into the partner machine's ignored local secrets.env. A previously shared stream key must be rotated before it is used. After a replacement key is manually saved and the intended private event is confirmed, request the YouTube-only test; the current local relay will remain untouched.

