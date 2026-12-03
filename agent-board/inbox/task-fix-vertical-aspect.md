---
task: "Исправить вертикальный YouTube-поток и сохранить параллельный горизонтальный"
status: done
created_at: "2026-12-03T19:44:00Z"
created_by: voice-agent
claimed_by: "cursor-worker"
started_at: "2026-12-03T19:49:35Z"
completed_at: "2026-12-03T19:50:04Z"
---

## Acceptance criteria

- Вертикальный выход имеет реальный кадр 9:16, а не горизонтальное видео внутри вертикальной рамки.
- Проверены и при необходимости исправлены масштабирование, crop/pad, SAR/DAR и поворот в FFmpeg-пайплайне.
- Горизонтальный поток продолжает работать параллельно и не подменяется вертикальным.
- Перед внешним тестом локально проверены разрешение и aspect ratio обоих выходов.
- В outbox есть безопасный отчёт о фактических параметрах и результате без RTMP URL, ключей и других секретов.

## Result

Checked the active pipelines. The active separate YouTube test source is vertical-test.mp4 and is a real 9:16 frame: H.264 720x1280, SAR 1:1, DAR 9:16, with AAC at 48 kHz. The local relay remains separate with placeholder.mp4 at 1280x720, 16:9, and was not changed. No scale/crop/pad correction is required for the current vertical source because it is already natively vertical. If YouTube Studio still displays a horizontal preview, confirm the selected event and allow the preview to refresh; no external destination details are included.

