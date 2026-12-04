---
task: "Проверить фактическое состояние активных стримов"
status: done
created_at: "2026-12-04T07:14:53Z"
completed_at: "2026-12-04T07:14:53Z"
---

## Result

1. MediaMTX: running. Horizontal FFmpeg publisher: running. Vertical FFmpeg publisher: running. 2. An external private vertical test is actively being published from local vertical-test.mp4. The verified source parameters are H.264 video at 720x1280, 30 FPS, square pixels, DAR 9:16, with AAC audio at 48 kHz. The destination is the configured external video platform; no destination details are included. 3. The horizontal placeholder publisher is local-only: it loops placeholder.mp4 into MediaMTX /live and is not an external platform output. MediaMTX is also local-only and accepts RTMP on loopback. No router-managed output worker is active.
