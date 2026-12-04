# Stream Router: карта входов, выходов и маршрутов

`secrets.env` хранит только секретные URL с ключами и не попадает в Git.
`router.config.json` хранит несекретную матрицу: что взять и куда отправить.

## Входы

| Input ID | Источник | Назначение |
| --- | --- | --- |
| `local-placeholder` | `placeholder.mp4`, 1280×720 | Горизонтальный тестовый ролик |
| `vertical-test-file` | `vertical-test.mp4`, 720×1280 | Вертикальный тестовый ролик |
| `obs-horizontal` | локальный MediaMTX `/live` | Горизонтальный вход OBS |

## Выходы

| Output ID | Переменная в `secrets.env` | Платформа | Профиль |
| --- | --- | --- | --- |
| `youtube-horizontal` | `YOUTUBE_URL` | YouTube horizontal | `copy` |
| `vk-vertical` | `VK_URL` | VK Live vertical | `vertical-720` |

## Маршруты

| Route ID | Вход | Выход | Что делает |
| --- | --- | --- | --- |
| `placeholder-to-youtube-horizontal` | `local-placeholder` | `youtube-horizontal` | Горизонтальный тест на YouTube |
| `vertical-test-to-platforms` | `vertical-test-file` | `vk-vertical` | Вертикальный тест в VK |

## Безопасная диагностика

1. Откройте `show-stream-status.bat`: он показывает вход, платформу, destination host, PID и свежесть лога, но скрывает ключи.
2. `RUNNING + updating` означает, что локальный FFmpeg-процесс жив и продолжает передавать данные.
3. Если это отображается, а в Studio нет эфира, проверяйте в кабинете платформы созданное событие и соответствие его stream key. Локальный RTMP-процесс не может определить, опубликован ли эфир платформой.
4. Если позднее добавите вертикальный YouTube-выход, создайте для него отдельный output, route и другой YouTube Live event/key.
