---
task: "Проверить фактическое состояние активных стримов"
status: done
created_at: "2026-12-04T07:12:00Z"
created_by: user
claimed_by: "cursor-worker"
started_at: "2026-12-04T07:14:52Z"
completed_at: "2026-12-04T07:14:53Z"
---

## Task

Проверь фактическое состояние прямо сейчас и ответь в `agent-board/outbox/`:

1. Запущены ли MediaMTX, горизонтальный FFmpeg publisher и вертикальный FFmpeg publisher (укажи отдельно для каждого).
2. Какой поток действительно публикуется во внешнюю платформу сейчас: источник, платформа и проверенные параметры. Если внешнего эфира нет, скажи это прямо.
3. Какие процессы или маршруты только локальные и не выходят в эфир.

Проверяй фактические процессы и конфигурацию, а не только предыдущие отчёты. Не публикуй RTMP URL, stream keys, IP-адреса назначения или иные секреты.



## Result

1. MediaMTX: running. Horizontal FFmpeg publisher: running. Vertical FFmpeg publisher: running. 2. An external private vertical test is actively being published from local vertical-test.mp4. The verified source parameters are H.264 video at 720x1280, 30 FPS, square pixels, DAR 9:16, with AAC audio at 48 kHz. The destination is the configured external video platform; no destination details are included. 3. The horizontal placeholder publisher is local-only: it loops placeholder.mp4 into MediaMTX /live and is not an external platform output. MediaMTX is also local-only and accepts RTMP on loopback. No router-managed output worker is active.

