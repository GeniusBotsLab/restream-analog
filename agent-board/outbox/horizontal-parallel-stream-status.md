---
task: "Горизонтальный тестовый стрим и проверка качества OBS"
status: blocked
completed_at: "2026-12-04T07:22:33Z"
---

## Result

- Created a local-only horizontal test asset: 20 seconds, H.264 video at 1280x720, 30 FPS, square pixels, DAR 16:9; AAC-LC mono audio at 48 kHz. Its only visible text is `test stream`.
- Added an isolated third-stream launcher template and ignored local destination/config files. It cannot start until the user provides the separate RTMP destination locally in `horizontal-stream.local.env`; therefore no second external RTMP URL or key was accessed or recorded.
- Verified the launcher blocks cleanly when local destination configuration is absent. Existing processes remain unchanged: MediaMTX running, local horizontal placeholder publisher running, vertical external test publisher running; no third horizontal external publisher is running.
- OBS diagnostic: no active OBS process or accessible local OBS profile/configuration was found during this check, so actual OBS encoder settings, platform quality status, and safe OBS corrections cannot yet be measured. The future isolated launcher is configured for H.264/AAC, 1280x720 at 30 FPS, 2-second keyframes, 4.5 Mbps CBR target/max rate, and 48 kHz AAC. Platform quality remains unverified until a real stream is sent and inspected by the platform.
- Blockers: the separate local RTMP destination is not yet configured, and OBS must be running or its intended profile made available for measurement.
