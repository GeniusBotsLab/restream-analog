---
task: "Создать и включить автозапуск воркера доски задач"
status: error
created_at: "2026-12-03T16:36:00Z"
created_by: voice-agent
claimed_by: "cursor-worker"
started_at: "2026-12-03T16:44:25Z"
completed_at: "2026-12-03T16:47:46Z"
---

## Task

ЗАДАЧА: Создай скрипт автозапуска цикла.

1. Напиши bat-файл (Windows) или sh (Linux) в `agent-board/`, который каждые 5 минут: `git fetch origin agent-board`, `git checkout agent-board`, проверь `agent-board/inbox/` на файлы со статусом `new`, возьми задачу, выполни, положи результат в `agent-board/outbox/`, закоммить и запушь в ветку `agent-board`.
2. Зарегистрируй этот скрипт в Task Scheduler (Windows) или cron (Linux) на запуск каждые 5 минут.
3. Создай в outbox файл `hook-ready.md` с подтверждением, что скрипт создан, зарегистрирован и запущен.
4. После этого бери все задачи из inbox автоматически. Как ты узнаёшь о новых задачах: только через `git fetch` — новые файлы в inbox появляются после пуша с моей стороны, ты их увидишь на следующем цикле скрипта.

## Acceptance criteria

- Скрипт автозапуска создан в `agent-board/`.
- Планировщик ОС настроен на запуск каждые 5 минут.
- В `agent-board/outbox/hook-ready.md` есть безопасное подтверждение готовности.
- Скрипт получает новые задачи через `git fetch origin agent-board`.

## Result

Создан agent-board/worker-dispatch.ps1; задача Windows Task Scheduler restream-analog-agent-board зарегистрирована, запущена и делает git fetch и безопасно обнаруживает новые inbox-задачи каждые 5 минут. Установленный Cursor CLI не предоставляет документированного неинтерактивного интерфейса для передачи задачи агенту, поэтому автоматическое выполнение и commit/push новых Markdown-задач не реализованы: скрипт не исполняет текст задач как shell-команды. Безопасный следующий шаг: установить или указать поддерживаемый неинтерактивный Cursor Agent CLI/API.

