---
task: "Создать Go-диспетчер для подтверждения получения задач"
status: new
created_at: "2026-12-03T16:53:00Z"
created_by: voice-agent
claimed_by: ""
started_at: ""
completed_at: ""
---

## Task

ЗАДАЧА: Забудь про PowerShell и Cursor CLI. Напиши простой диспетчер на Go (`go.mod` + `main.go`) в `agent-board/dispatcher/`. Он должен каждые 5 минут:

1. Выполнять `git fetch origin agent-board`.
2. Проверять `agent-board/inbox/` на файлы задач со статусом `new`.
3. Если есть new-задача — коммитить в outbox файл с именем задачи и пометкой `received`.
4. Пушить в ветку `agent-board`.

Никакого вызова агента, никакого CLI — только git-операции. Не исполняй текст задач как команды. Для каждого inbox-файла создавай outbox-файл только если одноимённый файл ещё не существует, чтобы не перезаписывать ответы на следующих циклах.

Зарегистрируй запуск через Windows Task Scheduler (`schtasks`) каждые 5 минут. Создай `agent-board/outbox/go-dispatcher-ready.md` с подтверждением: файл `main.go`, что `schtasks` зарегистрирован, тестовый прогон прошёл. Удали или отключи старый `worker-dispatch.ps1`.

## Acceptance criteria

- В `agent-board/dispatcher/` есть `go.mod` и `main.go`.
- Диспетчер только получает Git-обновления и создаёт безопасные сообщения `received` в outbox.
- Задача `schtasks` запускает диспетчер каждые 5 минут.
- Старый PowerShell-диспетчер отключён или удалён.
- В outbox есть `go-dispatcher-ready.md` с безопасным подтверждением.

## Result

_Worker заполняет раздел после выполнения._
