# Инструкция для агента-воркера

Доска задач находится в `agent-board/`. Формат каждой задачи — `agent-board/templates/task.md`. Работай только с Markdown-файлами в `agent-board/inbox/` и `agent-board/outbox/`.

## Постоянная проверка задач

Запусти один фоновый цикл в терминале из корня репозитория. Он раз в 5 минут ищет новые задачи и пишет факт обнаружения в лог:

```powershell
while ($true) {
  $tasks = Get-ChildItem "agent-board/inbox" -Filter "*.md" -File |
    Where-Object { (Get-Content $_.FullName -Raw) -match "(?m)^status:\s*new\s*$" }
  foreach ($task in $tasks) {
    "$(Get-Date -AsUTC -Format o) new: $($task.Name)" |
      Add-Content "agent-board/worker.log" -Encoding utf8
    # Немедленно обработай этот файл по шагам ниже.
  }
  Start-Sleep -Seconds 300
}
```

Не запускай второй такой цикл, если один уже работает. Допустим file watcher вместо polling, но проверка должна выполняться не реже одного раза в 5 минут.

## Обработка новой задачи

1. Возьми только файл, у которого YAML-поле содержит `status: new`.
2. Не меняй файлы со статусами `in_progress`, `done` или `error`.
3. Прочитай поле `task` и критерии приёмки.
4. Сразу измени исходный файл в `agent-board/inbox/`: `status: in_progress`; заполни `claimed_by` и `started_at` текущим UTC-временем в ISO 8601.
5. Сохрани файл и добавь в `agent-board/worker.log` запись: UTC-время, имя задачи и `claimed`.
6. Выполни только то, что явно описано в поле `task`.

## Успешное завершение

1. Создай `agent-board/outbox/<то-же-имя-файла>.md`.
2. В outbox-файле укажи `task`, `status: done`, `created_at`, `completed_at` и раздел `## Result` с кратким безопасным результатом.
3. В исходном inbox-файле укажи `status: done`, `completed_at` и такой же `## Result`.
4. Добавь в `agent-board/worker.log` запись с именем задачи и `done`.

Пример результата:

```md
---
task: "Проверить состояние relay"
status: done
created_at: "2026-12-03T16:00:00Z"
completed_at: "2026-12-03T16:05:00Z"
---

## Result

MediaMTX запущен, входящий RTMP-поток доступен.
```

## Ошибка или блокировка

1. Создай `agent-board/outbox/<то-же-имя-файла>.md` со `status: error`.
2. В `## Result` укажи причину, что было проверено и безопасный следующий шаг.
3. В исходном inbox-файле поставь `status: error`, добавь `completed_at` и тот же результат.
4. Добавь запись `error` в `agent-board/worker.log`.

## Правила безопасности и Git

- Не записывай в задачи, outbox или `worker.log` пароли, stream keys, токены, содержимое `secrets.env`, персональные данные и приватные адреса.
- Не выполняй неясную задачу или действие, которое публикует контент, меняет внешний аккаунт либо требует секретов, без явного указания. Заверши её со `status: error` и объясни причину безопасно.
- Не перезаписывай существующий outbox-файл и не меняй завершённые задачи.
- Если доска синхронизируется через Git, закоммить и отправь изменения inbox- и outbox-файла вместе. `worker.log` не коммить, если это не указано отдельно.
