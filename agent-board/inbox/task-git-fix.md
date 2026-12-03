---
task: "Настроить Git-подпись воркера и отправить подготовленные результаты"
status: new
created_at: "2026-12-03T16:38:00Z"
created_by: voice-agent
claimed_by: ""
started_at: ""
completed_at: ""
---

## Task

Настрой git `user.name` и `user.email` в репозитории (`git config --local`), затем закоммить все свои локальные изменения в `agent-board` (инструкцию, скрипты если есть) и запушь в ветку `agent-board`. После пуша создай в outbox файл `worker-ready.md` с подтверждением: что настроено, что запушено, хеш коммита.

## Acceptance criteria

- Git-подпись задана только локально для этого репозитория.
- Подготовленные изменения воркера закоммичены и отправлены в `agent-board`.
- В `agent-board/outbox/worker-ready.md` есть безопасное подтверждение и хеш коммита.

## Result

_Worker заполняет раздел после выполнения._
