---
task: "Перезапустить приватный тестовый вертикальный поток с обновлёнными данными"
status: done
created_at: "2026-12-03T19:41:00Z"
created_by: voice-agent
claimed_by: "cursor-worker"
started_at: "2026-12-03T19:44:37Z"
completed_at: "2026-12-03T19:45:05Z"
---

## Acceptance criteria

- Используются только локально сохранённые актуальные RTMP-данные из игнорируемого `secrets.env`.
- Тестовый вертикальный источник проверен перед внешней публикацией.
- Текущий локальный relay не прерван без необходимости.
- В outbox есть безопасный отчёт о фактическом результате, без URL, ключа или иных секретов.

## Result

Private vertical test restarted successfully using only the local ignored configuration. The checked source is vertical-test.mp4: H.264 video at 720x1280 with AAC audio at 48 kHz. A new FFmpeg publisher process is running for that source. The local MediaMTX relay remained running and was not restarted. YouTube Studio should be used to confirm receipt; no destination details or secrets are included.

