---
task: "Закрыть локальный RTMP relay от внешней сети"
status: new
created_at: "2026-12-03T18:02:00Z"
created_by: voice-agent
claimed_by: ""
started_at: ""
completed_at: ""
---

## Acceptance criteria

- MediaMTX принимает RTMP только на `127.0.0.1:1935`, а не на `0.0.0.0`.
- `start-relay.bat` корректно загружает переменные из `secrets.env` в Windows CMD.
- Проверено, что Windows Firewall не разрешает входящие подключения к TCP 1935 извне.
- В результате нет паролей, stream keys, токенов, приватных адресов или содержимого `secrets.env`.

## Result

1. Настрой MediaMTX так, чтобы RTMP-порт 1935 слушал только локальный интерфейс `127.0.0.1`, а не все интерфейсы `0.0.0.0`; поправь конфигурацию MediaMTX.
2. Исправь стартовый batch-файл: вместо `call secrets.env` используй корректный способ загрузки переменных окружения в Windows CMD, чтобы `secrets.env` подхватывался.
3. Проверь Windows Firewall и убедись, что TCP-порт 1935 не открыт наружу.
4. Проверь изменения локально и верни безопасный отчёт в outbox.
