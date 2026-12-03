---
task: "Подготовить второй тестовый YouTube-стрим на отдельном сервере"
status: error
created_at: "2026-12-03T18:11:00Z"
created_by: voice-agent
claimed_by: "cursor-worker"
started_at: "2026-12-03T18:14:35Z"
completed_at: "2026-12-03T18:14:35Z"
---

## Acceptance criteria

- Текущий локальный relay не прерывается и не меняется без необходимости.
- Второй сервер подготовлен для отдельного приватного тестового YouTube-стрима с заглушкой.
- RTMP URL и stream key не попадают в Git, доску задач, логи или отчёт.
- TCP 1935 не открыт наружу на втором сервере.
- В результате указан безопасный статус теста и необходимые следующие действия.

## Result

Not executed. This request requires an external YouTube Live event, a private RTMP destination/key, and access to a specified second server. No target account, server, or explicit confirmation to create and publish an external live event was provided. The current local relay was not changed or interrupted. Safe next step: provide the authorized second server and confirm the intended YouTube account/event; enter the destination only into that server's ignored local secrets file, then request the private test.

Данные YouTube RTMP уже подготовлены владельцем и сохранены только в локальном игнорируемом `secrets.env` на первом relay-хосте. Не запрашивай, не копируй и не раскрывай эти значения в Git, доске, логах или отчётах.

Задача на втором сервере остаётся заблокированной, пока владелец явно не подтвердит целевой YouTube event и не предоставит авторизованный доступ ко второму серверу. Не создавай внешний эфир и не меняй текущий relay без такого подтверждения.
