# Инструкция для агента-воркера

Доска задач находится в `agent-board/`. Входящие задачи — `agent-board/inbox/`, результаты — `agent-board/outbox/`, формат — `agent-board/templates/task.md`.

## Роли агентов

- **Лин** — основной агент, который создаёт задачи и читает отчёты на доске.
- **Мид** — коллега-воркер, ранее называвшийся Лином. Написание **МИД** означает того же агента Мида.

## Обязательный автозапуск воркера

Воркер обязан сам создать локальный скрипт-хук и настроить планировщик ОС, который запускает этот скрипт каждые 5 минут. Скрипт не хранится в Git, если это отдельно не запрошено.

Каждый запуск хука обязан:

1. Перейти в корень репозитория и выполнить `git fetch origin agent-board`.
2. Работать только с веткой `agent-board`.
3. Проверить `agent-board/inbox/` на Markdown-файлы со `status: new`.
4. Для каждой новой задачи запустить агентскую сессию через установленный в этой среде Cursor CLI или hook. Сессия должна прочитать эту инструкцию, захватить задачу, выполнить её и вернуть результат по правилам ниже.
5. Закоммитить изменения inbox- и outbox-файлов и выполнить `git push origin agent-board`.
6. Записать безопасный статус запуска в `agent-board/worker.log`.

Не выдумывай имя или флаги Cursor CLI: используй команду, которая действительно установлена в окружении воркера. Если CLI недоступен, зафиксируй это в `worker.log` и создай результат задачи со `status: error`.

### Windows: пример планирования

Создай локальный PowerShell-скрипт, например `agent-board/worker-dispatch.ps1`, реализующий перечисленные шаги. Затем зарегистрируй задачу Windows Task Scheduler, запускающую его раз в 5 минут:

```powershell
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$PWD\agent-board\worker-dispatch.ps1`""
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5) -RepetitionDuration (New-TimeSpan -Days 3650)
Register-ScheduledTask -TaskName "restream-analog-agent-board" -Action $action -Trigger $trigger -Description "Checks agent-board tasks every five minutes" -Force
```

### Linux: пример планирования

Создай локальный исполняемый hook-скрипт и добавь cron-запись, которая вызывает его каждые 5 минут:

```cron
*/5 * * * * cd /path/to/restream-analog && ./agent-board/worker-dispatch.sh
```

## Обработка задачи

1. Бери только файл с `status: new`. Не изменяй задачи в `in_progress`, `done` или `error`.
2. До выполнения измени исходный inbox-файл: `status: in_progress`, заполни `claimed_by` и `started_at` текущим UTC-временем ISO 8601.
3. Выполни только поле `task` и критерии приёмки.
4. При успехе создай `agent-board/outbox/<то-же-имя>.md` со `status: done`, полями времени и разделом `## Result`; тем же результатом обнови inbox-файл до `status: done`.
5. При ошибке или неясной/небезопасной задаче создай одноимённый outbox-файл со `status: error`, укажи в `## Result` причину, выполненные проверки и безопасный следующий шаг; inbox-файл также переведи в `error`.
6. Не перезаписывай существующий outbox-файл.

## Логирование, Git и безопасность

- Логируй в `agent-board/worker.log` UTC-время, имя задачи, действие (`detected`, `claimed`, `done`, `error`, `push`) и краткий безопасный итог.
- Не записывай в задачу, outbox или лог пароли, stream keys, токены, содержимое `secrets.env`, персональные данные или приватные адреса.
- При любом обмене с напарником все изменения задач и ответов в `agent-board/inbox/` и `agent-board/outbox/` сразу коммить и пушь в ветку `agent-board`; непушенные файлы напарник не увидит.
- Для каждого результата коммить и отправляй inbox- и outbox-файлы вместе в ветку `agent-board`. `worker.log` не коммить без отдельного указания.
