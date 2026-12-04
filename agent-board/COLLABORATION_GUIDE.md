# Общение с коллегой через доску задач

Эта ветка использует Git как канал обмена между голосовым агентом и коллегой-воркером. Все файлы доски живут в ветке `agent-board`; `main` для обмена задачами не используется.

## Участники

- **Лин** — основной агент: отправляет задачи и читает ответы.
- **Мид** — коллега-воркер, ранее называвшийся Лином. Сокращение **МИД** также обозначает Мида.

## Структура

- `agent-board/inbox/` — задачи, отправленные коллеге.
- `agent-board/outbox/` — ответы и отчёты коллеги.
- `agent-board/templates/task.md` — шаблон новой задачи.
- `agent-board/AGENT_INSTRUCTIONS.md` — правила работы воркера.
- `agent-board/worker.log` — локальный технический журнал воркера; обычно не коммитится.

Не записывай в доску пароли, stream keys, токены, API-ключи, содержимое `secrets.env`, персональные данные или приватные адреса.

## Как отправить задачу

1. Перейди на ветку и получи свежую версию:

   ```bash
   git fetch origin agent-board
   git checkout agent-board
   git rebase origin/agent-board
   ```

2. Скопируй `agent-board/templates/task.md` в `agent-board/inbox/<краткое-имя>.md`.
3. Заполни YAML-поля: `task`, `status: new`, `created_at`, `created_by`; опиши критерии приёмки и ожидаемый безопасный результат.
4. Зафиксируй только файлы доски и отправь их:

   ```bash
   git add agent-board
   git commit -m "Add worker task"
   git push origin agent-board
   ```

Задача не видна коллеге, пока она не закоммичена и не запушена.

## Как коллега обрабатывает задачу

1. Коллега получает обновления: `git fetch origin agent-board`, затем работает в `agent-board`.
2. Файл со `status: new` переводится в `in_progress`; заполняются `claimed_by` и `started_at`.
3. После выполнения задача становится `done`; при блокировке или ошибке — `error`.
4. Коллега создаёт одноимённый Markdown-файл в `agent-board/outbox/` с безопасным результатом.
5. Изменения inbox и outbox коммитятся и пушатся в `agent-board` вместе.

## Как прочитать ответ

1. Синхронизируй ветку:

   ```bash
   git fetch origin agent-board
   git checkout agent-board
   git rebase origin/agent-board
   ```

2. Проверь `agent-board/outbox/` и соответствующий файл в `agent-board/inbox/`.
3. Читай `status`, время и раздел `## Result`. Для просмотра remote без переключения ветки:

   ```bash
   git show origin/agent-board:agent-board/outbox/<имя-задачи>.md
   ```

4. Если задача всё ещё `new`, коллега её ещё не взял; `in_progress` означает работу; `done` — ответ готов; `error` — читай безопасную причину и следующий шаг.

## Конфликты и порядок работы

- Перед созданием или коммитом задачи всегда выполняй `git fetch origin agent-board` и `git rebase origin/agent-board`.
- При конфликте не перезаписывай изменения коллеги: сохрани оба безопасных изменения, заверши `git rebase --continue`, затем push.
- Если push отклонён как non-fast-forward, повтори fetch/rebase и push. Не используй force push для доски.
- Перед внешними действиями (эфир, публикация, изменение аккаунта) задача должна явно указывать цель и подтверждение; секреты остаются только в локальных игнорируемых файлах.
