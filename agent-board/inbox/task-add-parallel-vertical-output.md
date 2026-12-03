---
task: "Добавить отдельный вертикальный выход параллельно рабочему горизонтальному"
status: error
created_at: "2026-12-03T19:46:00Z"
created_by: voice-agent
claimed_by: "cursor-worker"
started_at: "2026-12-03T19:49:35Z"
completed_at: "2026-12-03T19:50:04Z"
---

## Acceptance criteria

- Рабочий горизонтальный поток остаётся без изменений: тот же источник, параметры и назначение.
- Добавлен независимый второй выход на отдельный локально сохранённый второй ключ/назначение.
- Второй выход кодируется в 9:16 и содержит вертикальный контент, а не горизонтальный кадр в вертикальной рамке.
- Для вертикального выхода явно заданы фильтр кадрирования/масштабирования, разрешение, square pixels и H.264/AAC; источник и ключи не раскрываются.
- Оба выхода проверены одновременно, а в outbox есть безопасный отчёт с фактическими разрешениями, путями и состояниями.

## Result

Not started. The existing local horizontal relay is healthy and remains unchanged: placeholder.mp4 at 1280x720 with AAC audio, published only locally through MediaMTX. The active separate vertical YouTube test is 720x1280, SAR 1:1, DAR 9:16 with H.264/AAC. No second local external destination is configured for an additional parallel horizontal YouTube output, so creating one would require a second authorized local-only destination/key and confirmation of the intended private event. No existing stream was changed.

