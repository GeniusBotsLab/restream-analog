# restream-analog

RTMP-ретранслятор для Windows и Linux VPS: OBS отправляет один поток в MediaMTX, а FFmpeg без повторного кодирования рассылает его на несколько платформ.

Поддерживаемая схема:

```text
OBS horizontal → rtmp://127.0.0.1:1935/live → MediaMTX → FFmpeg → YouTube / Twitch / Kick / Facebook
OBS vertical → rtmp://127.0.0.1:1935/live2 → MediaMTX → FFmpeg → YouTube Vertical
```

Это не облачный сервис и не заменяет Restream: все исходящие потоки уходят прямо с вашего интернета. Он экономит платную подписку, но не экономит исходящую скорость. При четырёх площадках ориентируйтесь на сумму их битрейтов плюс запас.

## Что внутри

- `mediamtx.yml` — принимает два локальных RTMP-потока от OBS: горизонтальный `127.0.0.1:1935/live` и вертикальный `127.0.0.1:1935/live2`.
- `start-relay.bat` — запускает MediaMTX, горизонтальную рассылку на 4 платформы и отдельную вертикальную рассылку на YouTube. Поддерживает вход от OBS или локальную тестовую заглушку.
- `stop-relay.bat` — останавливает окно локального MediaMTX.
- `linux/` — systemd-юниты и скрипт быстрого развёртывания на Debian/Ubuntu VPS.
- `bin/` — локально скачанные MediaMTX и FFmpeg; каталог не попадает в Git.
- `downloads/` — скачанные архивы; каталог не попадает в Git.

## Установка

1. Скачайте MediaMTX для Windows x64 из официального релиза: https://github.com/bluenviron/mediamtx/releases
2. Скачайте Windows-сборку FFmpeg с одного из источников, на которые ссылается FFmpeg: https://www.ffmpeg.org/download.html
3. Распакуйте `mediamtx.exe` в `bin\mediamtx\`, а `ffmpeg.exe` — в `bin\ffmpeg\`.

В этой рабочей копии файлы уже лежат в указанных каталогах. Они игнорируются Git, чтобы бинарники не попали в публичный репозиторий.

## Получение URL и stream key

Никогда не вставляйте ключи в Git, не публикуйте скриншоты с ключами и не отправляйте их в чат.

| Платформа | Где взять |
| --- | --- |
| YouTube | YouTube Studio → Создать → Начать трансляцию → Stream key. Сервер: `rtmp://a.rtmp.youtube.com/live2`. |
| Twitch | Twitch Creator Dashboard → Settings → Stream → Primary Stream Key. Сервер: `rtmp://live.twitch.tv/app`. |
| Kick | https://dashboard.kick.com/channel/stream → Stream URL and Key. Используйте URL, показанный в панели. На момент подготовки скрипта Kick документирует `rtmps://fa723fc1b171.global-contribute.live-video.net:443/app`. |
| Facebook | Создайте эфир в Live Producer: https://www.facebook.com/live/producer. Скопируйте **Server URL** и **Stream key** именно из созданного эфира. Не используйте непроверенный общий URL: Facebook выдаёт endpoint для конкретного события/региона. |

Официальные справки: Kick — https://help.kick.com/en/articles/7066931-how-to-stream-on-kick-com ; Facebook — https://www.facebook.com/business/help/587160588142067 .

## Настройка и запуск

1. Скопируйте шаблон в локальный файл с секретами, который не попадёт в Git:

   ```bat
   copy secrets.env.example secrets.env
   ```

2. Откройте `secrets.env` и заполните полные URL назначений (`YOUTUBE_URL`, `TWITCH_URL`, `KICK_URL`, `FACEBOOK_URL`) и учётные данные `RTMP_PUBLISH_USER` / `RTMP_PUBLISH_PASS`. Ключи должны остаться только в этом локальном файле.

3. Для обычного эфира задайте `set "INPUT_MODE=obs"` и запустите `start-relay.bat`. Окно сначала запустит MediaMTX, затем FFmpeg будет ждать входящий поток.
4. В OBS откройте **Настройки → Трансляция → Пользовательский**:
   - Server: `rtmp://127.0.0.1:1935/live`
   - Stream Key: оставьте пустым.
5. Нажмите **Начать трансляцию** в OBS. FFmpeg начнёт рассылать этот же горизонтальный поток на все настроенные площадки.
6. Проверьте состояние приёма в YouTube Studio, Twitch Creator Dashboard, Kick Creator Dashboard и Facebook Live Producer.
7. Для остановки сначала нажмите **Остановить трансляцию** в OBS, затем закройте окно FFmpeg и запустите `stop-relay.bat`.

### Режимы входа

В `secrets.env` используется `INPUT_MODE`:

- `INPUT_MODE=obs` — стандартный режим. MediaMTX ожидает OBS на `rtmp://127.0.0.1:1935/live` (и отдельный вертикальный вход `/live2`).
- `INPUT_MODE=placeholder` — тест без OBS. `start-relay.bat` циклически публикует локальный `placeholder.mp4` в `rtmp://localhost:1935/live` командой FFmpeg с `-stream_loop -1`, H.264 и AAC. Горизонтальная рассылка получает тот же RTMP-вход. Вертикальный выход в этом режиме не запускается.

`placeholder.mp4` — локально генерируемый тестовый файл, намеренно исключён из Git. Если его нет, скрипт остановится с понятной ошибкой. Для этого локального FFmpeg-паблишера MediaMTX допускает публикацию `live` только с loopback-адреса; внешние OBS-паблишеры по-прежнему требуют `RTMP_PUBLISH_USER` и `RTMP_PUBLISH_PASS`.

## Маршрутизатор потоков (Windows, agent-only)

`router.ps1` запускает независимый FFmpeg-worker для каждой связи `route → output`. Управление выполняется только изменением конфигурации и командами агента: пользовательской админки нет.

1. Скопируйте `router.config.example.json` в локальный игнорируемый `router.config.json`.
2. Опишите любое число `inputs`, `outputs` и `routes`. Входы имеют уникальный `id` и поддерживают `file` (с `loop: true`), `rtmp` и любой читаемый FFmpeg URL (`ffmpeg`). Выход указывает только имя переменной `destinationVar`; сам URL находится исключительно в `secrets.env`.
3. Проверьте конфигурацию: `powershell -NoProfile -File router.ps1 validate`.
4. Запустите маршруты: `start-router.bat`. Остановите только router-workers: `powershell -NoProfile -File router.ps1 stop`. Статус PID: `powershell -NoProfile -File router.ps1 status`.

Каждая связь создаёт отдельный FFmpeg-процесс, поэтому сбой несвязанного выхода не останавливает другие маршруты. Профили: `copy`, `horizontal-720` (scale/pad, 1280×720) и `vertical-720` (scale/crop, 720×1280); перекодирующие профили используют H.264, AAC 48 kHz и `setsar=1`. Перед запуском проверяется уникальность ID, ссылки input/output и наличие значения требуемой локальной переменной назначения. Не запускайте маршруты без явного локального назначения и разрешения на внешний тест.

## Быстрый запуск на Linux VPS

Локальный вариант остаётся рабочим, но MediaMTX и FFmpeg можно перенести на VPS: OBS отправляет один защищённый RTMP-поток на VPS, а VPS рассылает его площадкам. На новом Debian/Ubuntu сервере:

1. Установите Git и клонируйте: `git clone https://github.com/GeniusBotsLab/restream-analog.git /opt/restream-analog`.
2. Запустите `cd /opt/restream-analog && sudo ./linux/deploy.sh`. Скрипт установит FFmpeg и firewall, скачает MediaMTX, создаст systemd-службы и безопасный шаблон `/etc/restream-analog/secrets.env`.
3. Заполните `/etc/restream-analog/secrets.env`: publisher-логин/пароль RTMP, `OBS_ALLOWED_CIDR` (внешний IP OBS с маской `/32`) и хотя бы один полный URL назначения. Затем повторите `sudo ./linux/deploy.sh`.
4. MediaMTX слушает `0.0.0.0:1935`, но firewall разрешает TCP 1935 только `OBS_ALLOWED_CIDR`. Административные API, HLS, WebRTC и SRT выключены.
5. При включённой MediaMTX-аутентификации в OBS выберите **Настройки → Трансляция → Пользовательский**. В поле Server укажите `rtmp://VPS_HOST:1935/live?user=OBS_USER&pass=OBS_PASSWORD`; поле Stream Key оставьте пустым. Не используйте `OBS_USER:OBS_PASSWORD` как stream key и не вводите их в отдельные OBS-поля аутентификации: MediaMTX для RTMP принимает credentials только как параметры `user` и `pass` в URL.
6. Для вертикального входа используйте `rtmp://VPS_HOST:1935/live2` с теми же учётными данными. FFmpeg на VPS читает MediaMTX локально.

`mediamtx.service` и `restream-relay.service` включены в автозапуск. Логи: `journalctl -u mediamtx.service -f` и `journalctl -u restream-relay.service -f`. Перед эфиром проверьте вход на приватной трансляции. Если IP OBS меняется, используйте VPN или обновите firewall-правило; не запускайте `--allow-unrestricted`, если можете этого избежать.

## Второй вертикальный поток для YouTube

Вертикальный поток — независимая трансляция в формате 9:16 с **отдельным** ключом YouTube. Это не та же самая трансляция, что горизонтальный эфир: в YouTube Studio создайте второй эфир или используйте отдельный stream key, предназначенный для vertical live.

### Важное ограничение OBS

Обычный OBS отправляет один исходящий поток одной кнопкой **Начать трансляцию**. Чтобы одновременно передать горизонтальный `live` и вертикальный `live2`, выберите один из вариантов:

1. Запустите второй экземпляр OBS с отдельным профилем и коллекцией сцен: первый отправляет 16:9 в `live`, второй — 9:16 в `live2`.
2. Используйте проверенный плагин/инструмент с отдельным vertical canvas и отдельным RTMP-output, совместимый с вашей версией OBS.

### Настройка второй OBS-сцены / второго экземпляра

1. Создайте отдельный профиль или вторую коллекцию сцен с названием `Vertical`.
2. В **Настройки → Видео** задайте базовое и выходное разрешение `1080×1920`, FPS `30`.
3. Расположите камеру, текст и захват экрана крупно: мелкие элементы 16:9 в вертикальной композиции будут нечитаемыми.
4. В **Настройки → Трансляция → Пользовательский** укажите:
   - Server: `rtmp://127.0.0.1:1935/live2`
   - Stream Key: оставьте пустым.
5. Укажите второй полный URL YouTube в `YOUTUBE_VERTICAL_URL` файла `secrets.env`.
6. Запустите `start-relay.bat`, затем запустите оба потока OBS. В отдельном окне `FFmpeg YouTube Vertical` появится вход с `live2` и отправка в YouTube.

Используйте H.264/AVC, CBR, keyframe interval 2 секунды и AAC 48 kHz. Для первого теста вертикального эфира начните с 1080×1920, 30 FPS и 3500–4500 Kbps, если интернет имеет запас для дополнительного исходящего потока.

## Тест без внешних платформ

До вставки реальных ключей можно проверить только входящий RTMP:

1. Запустите `bin\mediamtx\mediamtx.exe mediamtx.yml`.
2. В первом OBS задайте `rtmp://127.0.0.1:1935/live` как Server, во втором — `rtmp://127.0.0.1:1935/live2`; ключи оставьте пустыми.
3. Начните обе трансляции и убедитесь, что в окне MediaMTX есть сообщения о публикации путей `live` и `live2`.

## Рекомендованные общие параметры OBS

- Кодировщик: H.264/AVC.
- Rate control: CBR.
- Keyframe interval: 2 секунды.
- Audio: AAC, 48 kHz, stereo.
- Начните с 1280×720, 30 FPS и 3000–3500 Kbps. После стабильного теста повышайте качество только если исходящая скорость выдерживает **сумму** потоков: для 4 площадок с 3500 Kbps это не менее 14 Mbps полезной отдачи, лучше иметь заметный запас.

Kick документирует максимум 8000 Kbps, 1920×1080, 60 FPS и H.264/CBR. При одном общем потоке используйте самые консервативные требования среди выбранных платформ.

## Безопасность и ограничения

- `mediamtx.yml` слушает `0.0.0.0:1935` для VPS-входа, но publisher-аутентификация обязательна. Firewall должен ограничивать TCP 1935 IP-адресом OBS или VPN-подсетью.
- `-c copy` не перекодирует видео: все платформы получают формат, который выдаёт OBS. Если одна из них отклоняет формат, исправляйте настройки OBS, а не relay.
- Вертикальный выход YouTube — дополнительный исходящий поток. Учтите его битрейт при расчёте upload, даже если горизонтальный поток уже работает стабильно.
- Опция `onfail=ignore` помогает остальным выходам остаться активными, если одна площадка временно недоступна.
- Параллельный стрим разрешён не всеми программами и не во всех условиях. Перед эфиром проверьте действующие правила каждой платформы и настройки монетизации/эксклюзивности своего аккаунта.
- TikTok — опциональное назначение Linux fanout: задайте `TIKTOK_URL` в локальном `/etc/restream-analog/secrets.env`, только если аккаунт получил LIVE/RTMP URL и ключ. Доступ зависит от региона и статуса аккаунта.

## Лицензии и источники

- MediaMTX: MIT, исходный код и релизы — https://github.com/bluenviron/mediamtx
- FFmpeg: LGPL/GPL в зависимости от сборки — https://ffmpeg.org/legal.html
- Windows-сборка FFmpeg в этой установке: gyan.dev, указана на официальной странице загрузки FFmpeg.
