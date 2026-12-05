# Windows: локальный relay и router

Все Windows-файлы находятся в `windows\`. Запускайте команды из этого каталога или двойным кликом по `.bat`-файлам.

## 1. Бинарные файлы

Скачайте Windows-сборки FFmpeg и MediaMTX и распакуйте их так:

- `windows\bin\ffmpeg\ffmpeg.exe`
- `windows\bin\ffmpeg\ffprobe.exe`
- `windows\bin\mediamtx\mediamtx.exe`

## 2. Локальная конфигурация

Скопируйте `secrets.env.example` в `secrets.env` и заполните значения локально. Файл содержит Windows-синтаксис `set "NAME=VALUE"` и не должен попадать в Git.

Для отдельного горизонтального теста скопируйте `horizontal-stream.local.env.example` в `horizontal-stream.local.env`.

Для удалённого OBS при необходимости создайте игнорируемый файл `remote-obs-connection.local.env`:

set "OBS_REMOTE_RTMP_SERVER=rtmp://HOST:1935/live"
set "OBS_REMOTE_RTMP_KEY=${OBS_REMOTE_RTMP_KEY}"
set "OBS_REMOTE_PUBLISHER_IP=${OBS_REMOTE_PUBLISHER_IP}"

Ключи и полные RTMP URL не печатайте и не коммитьте. Без `OBS_REMOTE_PUBLISHER_IP` MediaMTX разрешает публикацию только с `127.0.0.1`. IP также можно передать параметром:

powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start-mediamtx.ps1 -PublisherIp ${OBS_REMOTE_PUBLISHER_IP}

## 3. Запуск relay

Запустите `start-relay.bat`. Он запускает MediaMTX и relay согласно `secrets.env`.

Для остановки используйте `stop-relay.bat`.

## 4. Router

Скопируйте `router.config.example.json` в `router.config.json`, затем настройте маршруты и соответствующие переменные назначений в `secrets.env`.

Команды:

- `start-router.bat -Route <route-id>` — запустить один маршрут.
- `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\router.ps1 -Action validate` — проверить конфигурацию.
- `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\router.ps1 -Action status` — показать workers.
- `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\router.ps1 -Action stop` — остановить workers.
- `start-auto-source-router.bat` — переключать OBS и тестовые источники автоматически.

## 5. Статус

- `show-stream-status.bat` — статус исходящих потоков.
- `show-obs-receiver-status.bat` — статус MediaMTX и входящего OBS.
- `check-remote-obs-ready.bat` — проверка готовности receiver перед подключением удалённого OBS.

Все состояния, PID-файлы и логи router хранятся в `windows\.router-state\`.
