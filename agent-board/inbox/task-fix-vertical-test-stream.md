---
task: "Исправить пайплайн и запустить тестовый вертикальный поток"
status: error
created_at: "2026-12-03T19:32:00Z"
created_by: voice-agent
claimed_by: "cursor-worker"
started_at: "2026-12-03T19:34:28Z"
completed_at: "2026-12-03T19:38:05Z"
---

## Acceptance criteria

- Диагностирована и исправлена причина показа сетки вместо тестового вертикального видео.
- Для публикации используется локальный вертикальный тестовый MP4 с видео и аудио.
- Текущий локальный relay не прерван без необходимости.
- Внешний тест использует только локально сохранённые актуальные RTMP-данные; секреты не попадают в Git, доску или отчёт.
- В outbox есть безопасный отчёт о фактическом результате запуска.

## Result

Pipeline diagnosis completed. The previous YouTube test used the horizontal placeholder.mp4, whose test-grid image caused the observed output. A new local vertical-test.mp4 was generated and verified: H.264 video at 720x1280, 30 FPS, with AAC audio at 48 kHz. The local MediaMTX relay was not changed or interrupted. External publication was not restarted because the previously used YouTube key was exposed through a Windows FFmpeg process command line and must be rotated first. Safe next step: replace the YouTube key locally, then explicitly confirm the private vertical test.

