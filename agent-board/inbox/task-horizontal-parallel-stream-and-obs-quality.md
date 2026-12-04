---
task: "Горизонтальный тестовый стрим и проверка качества OBS"
status: blocked
created_at: "2026-12-04T07:16:00Z"
created_by: user
claimed_by: "cursor-worker"
started_at: "2026-12-04T07:19:29Z"
completed_at: "2026-12-04T07:22:33Z"
---

## Контекст и ограничения

- Текущий вертикальный эфир «live SpaceX launch today» не останавливать, не перенастраивать и не затрагивать.
- Работать параллельно с ним. Не добавлять в Git RTMP URL, stream keys, IP-адреса назначения или другие секреты.
- Второе RTMP-назначение и ключ пользователь предоставит отдельно. Вводить их только в локальный игнорируемый secrets/config-файл и использовать для отдельного третьего стрима.

## Задача

1. Создать локальное тестовое видео в стиле текущего вертикального теста: карточка/квадрат, ориентированный под мобильный просмотр, но в горизонтальном кадре 16:9. Единственная надпись на видео — строго `test stream` (нижний регистр; без других текстов). У видео должен быть корректный звуковой трек.
2. После того как пользователь локально предоставит второе RTMP-назначение и ключ, настроить и запустить из этого горизонтального видео независимый третий стрим. Он не должен изменять текущий вертикальный эфир и существующий локальный горизонтальный relay.
3. Диагностировать качество отдельного стрима пользователя через OBS: проверить фактический битрейт, кодек, FPS, ключевые кадры, rate control и прочие параметры, которые могут не соответствовать рекомендациям целевой платформы. Внести безопасные локальные корректировки, чтобы добиться рекомендуемого платформой качества. Не обещай статус `excellent`: он определяется самой платформой после получения стабильного потока; зафиксируй фактические параметры и наблюдаемый статус после проверки.

## Acceptance criteria

- Новый горизонтальный ролик имеет проверенные 16:9, square pixels, H.264/AAC и единственную видимую надпись `test stream`.
- Третий стрим запускается только после локального ввода предоставленных пользователем секретов и изолирован от вертикального эфира.
- В outbox есть безопасный отчёт: параметры ролика, состояния всех затронутых процессов, настройки/результаты диагностики OBS, фактический платформенный статус и оставшиеся блокеры.


## Result

- Created a local-only horizontal test asset: 20 seconds, H.264 video at 1280x720, 30 FPS, square pixels, DAR 16:9; AAC-LC mono audio at 48 kHz. Its only visible text is `test stream`.
- Added an isolated third-stream launcher template and ignored local destination/config files. It cannot start until the user provides the separate RTMP destination locally in `horizontal-stream.local.env`; therefore no second external RTMP URL or key was accessed or recorded.
- Verified the launcher blocks cleanly when local destination configuration is absent. Existing processes remain unchanged: MediaMTX running, local horizontal placeholder publisher running, vertical external test publisher running; no third horizontal external publisher is running.
- OBS diagnostic: no active OBS process or accessible local OBS profile/configuration was found during this check, so actual OBS encoder settings, platform quality status, and safe OBS corrections cannot yet be measured. The future isolated launcher is configured for H.264/AAC, 1280x720 at 30 FPS, 2-second keyframes, 4.5 Mbps CBR target/max rate, and 48 kHz AAC. Platform quality remains unverified until a real stream is sent and inspected by the platform.
- Blockers: the separate local RTMP destination is not yet configured, and OBS must be running or its intended profile made available for measurement.

