---
task: "Исправить вертикальный YouTube-поток и сохранить параллельный горизонтальный"
status: done
created_at: "2026-12-03T19:50:04Z"
completed_at: "2026-12-03T19:50:04Z"
---

## Result

Checked the active pipelines. The active separate YouTube test source is vertical-test.mp4 and is a real 9:16 frame: H.264 720x1280, SAR 1:1, DAR 9:16, with AAC at 48 kHz. The local relay remains separate with placeholder.mp4 at 1280x720, 16:9, and was not changed. No scale/crop/pad correction is required for the current vertical source because it is already natively vertical. If YouTube Studio still displays a horizontal preview, confirm the selected event and allow the preview to refresh; no external destination details are included.
