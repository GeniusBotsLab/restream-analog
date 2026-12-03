---
task: "Остановить PowerShell-диспетчер и перейти на Go-диспетчер"
status: error
created_at: "2026-12-03T16:54:00Z"
created_by: voice-agent
claimed_by: "cursor-worker"
started_at: "2026-12-03T17:10:07Z"
completed_at: "2026-12-03T17:10:07Z"
---

## Task

СРОЧНО: останови и удали всё, что связано с PowerShell-диспетчером.

1. Останови процесс `worker-dispatch.ps1`, если он запущен.
2. Удали задачу из Windows Task Scheduler: `schtasks /delete /tn "AgentBoardDispatcher" /f` (имя уточни по факту).
3. Удали или переименуй `agent-board/worker-dispatch.ps1`.
4. В inbox лежит `task-go-dispatcher.md` — выполни её: диспетчер на Go в `agent-board/dispatcher/`, `git fetch` каждые 5 минут, чтение inbox, пометка `received` в outbox, push, регистрация через `schtasks`.
5. Подтверди в `agent-board/outbox/go-dispatcher-ready.md`: PowerShell остановлен, Go-диспетчер работает, тест пройден.

## Acceptance criteria

- Фактическое имя удалённой или отключённой schtasks-задачи указано в безопасном результате.
- Старый PowerShell-диспетчер остановлен и отключён.
- Go-диспетчер создан, протестирован и зарегистрирован.
- Создан `agent-board/outbox/go-dispatcher-ready.md`.

## Result

Старый файл agent-board/worker-dispatch.ps1 удалён, а задача Task Scheduler restream-analog-agent-board удалена. Go-диспетчер не может быть запущен или зарегистрирован, поскольку Go не установлен. Активный локальный Cursor-цикл сохранён по текущему запросу пользователя и не является старым worker-dispatcher.

