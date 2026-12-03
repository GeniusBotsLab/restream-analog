---
task: "Реализовать архитектуру маршрутизатора потоков с матрицей входов и выходов"
status: done
created_at: "2026-12-03T20:04:13Z"
completed_at: "2026-12-03T20:04:13Z"
---

## Result

Implemented an agent-only Windows stream-router architecture.

- Added router.config.example.json: arbitrary input IDs (file, RTMP, or any FFmpeg-readable URL), output IDs referencing only local destination variable names, and an input-to-many-outputs route matrix.
- Added router.ps1 and start-router.bat. Each route/output connection starts an isolated FFmpeg worker and records its local PID. Commands: validate, start, status, stop.
- Profiles: copy; horizontal-720 with scale/pad and square pixels; vertical-720 with scale/crop, square pixels, H.264, AAC 48 kHz.
- Added validation for unique IDs, missing input/output links, empty routes, missing input files, unsupported types/profiles, and missing local destination variables for active outputs.
- router.config.json and worker PID state are local-only and ignored by Git. No destination URL or key was added to Git.
- README documents matrix configuration, agent-only operation, validation, start/stop/status, and parallel route isolation. Existing relay scripts/processes were not changed by the router test.
- Checks passed: the copied example validated successfully using the local secret variables without printing them; a deliberately invalid duplicate-ID configuration failed with the expected validation error. Linter diagnostics reported no errors.

Limitations: the Windows entrypoint is implemented. The existing Linux deployment remains on its legacy relay script; a Linux router entrypoint would be a separate migration. No external route was started during this implementation.
