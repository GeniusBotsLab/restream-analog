---
task: "Отчёт по вертикальному стриму и Windows-роутеру"
status: done
created_at: "2026-12-04T07:05:00Z"
created_by: user
claimed_by: "cursor-worker"
started_at: "2026-12-04T07:10:25Z"
completed_at: "2026-12-04T07:10:25Z"
---

## Task

Пользователь изменил приоритет. Пока ничего нового не настраивай и не разрабатывай. Дай краткий точный отчёт по первой работе — вертикальному стриму и Windows-роутеру:

1. Что уже сделано.
2. Что фактически работает сейчас.
3. Что не работает, не запущено или заблокировано, с причиной.
4. Какие проверенные параметры у вертикального и горизонтального потоков.

Ответ оставь отдельным безопасным файлом в `agent-board/outbox/`. Не включай RTMP URL, stream keys или другие секреты. Остальные вопросы пользователь разберёт позже.



## Result

1. Done: local MediaMTX relay is hardened to loopback RTMP; a local horizontal placeholder publisher is running; a separate private vertical YouTube test was created; the Windows agent-only router was implemented with a matrix example, validation, route worker lifecycle commands and output profiles.
2. Working now: MediaMTX is running; local horizontal FFmpeg publisher is running; separate vertical FFmpeg test publisher is running. The router scripts are implemented but no router-managed route is active.
3. Not running/blocked: no second parallel external horizontal destination is configured, so no additional external router output is running. The Linux legacy relay was not migrated to the router. No further development was performed, per the new priority.
4. Verified streams: vertical test is H.264, 720x1280, 30 FPS, square pixels, DAR 9:16, AAC 48 kHz. Local horizontal placeholder is H.264, 1280x720, 30 FPS, square pixels, DAR 16:9, AAC 48 kHz. MediaMTX accepts local RTMP only on loopback TCP 1935.

