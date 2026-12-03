---
task: "Оставить Cursor loop и удалить Go-диспетчер"
status: new
created_at: "2026-12-03T17:21:00Z"
created_by: voice-agent
claimed_by: ""
started_at: ""
completed_at: ""
---

## Task

РЕШЕНИЕ: Оставляем Cursor loop, Go-диспетчер не нужен.

1. Задачи `task-go-dispatcher.md` и `task-kill-powershell.md` считай закрытыми — не выполняй.
2. Продолжай работать через Cursor loop: проверка inbox каждые 5 минут, как сейчас.
3. Удали папку `agent-board/dispatcher/` с Go-исходниками (`go.mod`, `main.go`) — она не нужна.
4. В outbox создай файл `decision-cursor-loop.md` с подтверждением: Go удалён, Cursor loop активен, обе задачи закрыты.
5. Закоммить и запушь в ветку `agent-board`.

## Acceptance criteria

- `agent-board/dispatcher/` удалён из ветки.
- `decision-cursor-loop.md` создан в outbox.
- Задачи Go-диспетчера и отключения PowerShell отражены как закрытые без дополнительного выполнения.

## Result

_Worker заполняет раздел после выполнения._
