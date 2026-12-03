---
task: "Настроить второй YouTube-стрим после локального ввода RTMP-данных"
status: new
created_at: "2026-12-03T18:22:00Z"
created_by: voice-agent
claimed_by: ""
started_at: ""
completed_at: ""
---

## Acceptance criteria

- RTMP URL и stream key остаются только в локальном игнорируемом `secrets.env` машины напарника.
- Второй FFmpeg публикует `placeholder.mp4` в YouTube RTMP.
- Текущий локальный relay на `127.0.0.1:1935` не изменён и не прерван.
- В outbox есть безопасный отчёт без RTMP URL, ключа и других секретов.

## Result

Пользователь вручную вставит YouTube RTMP URL и stream key в локальный `secrets.env` на машине напарника. Не запрашивай, не выводи, не коммить и не копируй эти данные в Git, inbox, outbox или логи.

После локального заполнения `secrets.env`:

1. Прочитай RTMP-данные только из локального `secrets.env`.
2. Запусти отдельный FFmpeg для публикации `placeholder.mp4` в YouTube RTMP endpoint с H.264 1280×720 и AAC 48 kHz.
3. Не трогай и не прерывай текущий локальный relay на `127.0.0.1:1935`.
4. Проведи приватный тест и создай в outbox безопасный отчёт о запуске, состоянии потока и дальнейших шагах без раскрытия секретов.
