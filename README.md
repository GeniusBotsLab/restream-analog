# restream-analog

Self-hosted stream router for RTMP/SRT inputs, MediaMTX and isolated platform outputs.

`restream-analog` — самостоятельный роутер трансляций для OBS и любых совместимых RTMP/SRT-источников. Он принимает входящие потоки через MediaMTX, направляет их по матрице маршрутов на независимые выходы и сохраняет эфиры на платформах при краткой потере входа.

Проект не является облачным сервисом: все исходящие трансляции отправляются непосредственно с вашего сервера. Нужна исходящая пропускная способность, достаточная для суммы битрейтов включённых выходов.

## Возможности

- Неограниченное число RTMP-входов и выходов в пределах ресурсов сервера.
- Матрица маршрутов: один вход → много платформ, несколько независимых входов, горизонтальные и вертикальные профили.
- MediaMTX принимает RTMP и, при включении в конфигурации, SRT.
- Fallback-заставка при паузе или обрыве входа без завершения сессий на платформах.
- Изоляция выходов: ошибка или backoff одного назначения не останавливает остальные.
- Отдельные логи процессов, статус JSON и healthcheck.
- Генерация MediaMTX-конфигурации из `routes.json`.
- Секреты хранятся вне репозитория в `/etc/restream-analog/secrets.env`.

## Архитектура: ∞ входов → матрица → ∞ выходов

```text
 OBS / RTMP source                  restream-analog server
┌──────────────────┐       ┌───────────────────────────────────────────────────────────┐
│ OBS horizontal   │──────▶│ MediaMTX ingest: rtmp://HOST:1935/in/obs-main             │
└──────────────────┘       │                          │                                │
                           │                          ▼                                │
┌──────────────────┐       │                     supervisor                            │
│ OBS vertical     │──────▶│                          │                                │
└──────────────────┘       │          ┌───────────────┴───────────────┐                │
                           │          ▼                               ▼                │
┌──────────────────┐       │  feeder: live                    feeder: заставка         │
│ SRT source       │──────▶│          │                               │                │
└──────────────────┘       │          └───────────────┬───────────────┘                │
                           │                          ▼                                │
                           │                     pipe-relay                            │
                           │                          │                                │
                           │                    program-энкодер                         │
                           │                          │                                │
                           │        ┌─────────────────┼─────────────────┐              │
                           │        ▼                 ▼                 ▼              │
                           │ out/<id>             out/<id>           out/<id>          │
                           │   ffmpeg               ffmpeg             ffmpeg          │
                           └─────────────┼─────────────────┼─────────────────┼─────────┘
                                         ▼                 ▼                 ▼
                                      Platform A        Platform B        Platform N
```

Для каждого входа MediaMTX принимает публикацию и предоставляет локальный источник для feeder. Feeder поддерживает live-подачу и fallback-заставку: при исчезновении публикации он сохраняет непрерывность program-потока, используя изображение или цвет из настройки fallback.

`pipe-relay` передаёт program-поток между локальными процессами через pipe, а не через UDP loopback. Program-энкодер приводит поток к параметрам профиля, после чего для каждого `out/<id>` запускается отдельный FFmpeg-процесс. Каждый выход публикуется независимо: ошибка, reconnect или backoff одной платформы не останавливает остальные выходы и не меняет состояние других входов.

Вся матрица задаётся в `config/routes.json` или в рабочем файле конфигурации:

- входы и их идентификаторы;
- выходы и маршруты между входами и выходами;
- видео- и аудиопрофили;
- fallback-заставка;
- RTMP, SRT и API-порты;
- пути логов и состояния;
- параметры панели управления.

URL платформ и другие секреты не хранятся в JSON: используются только переменные окружения из env-файла, например `${PLATFORM_A_RTMP_URL}`.

## Быстрый старт Linux

Требуются Linux с `systemd`, Python 3, доступ в интернет для установки зависимостей и права `sudo`.

1. Клонируйте репозиторий и перейдите в каталог проекта.

   ```bash
   git clone https://example.invalid/restream-analog.git /opt/restream-analog
   cd /opt/restream-analog
   ```

2. Посмотрите план установки. Без `--apply` скрипт ничего не изменяет.

   ```bash
   sudo deploy/install.sh
   ```

3. Выполните установку.

   ```bash
   sudo deploy/install.sh --apply
   ```

4. Создайте файл секретов и ограничьте права.

   ```bash
   sudo install -m 0600 -o root -g root config/secrets.env.example /etc/restream-analog/secrets.env
   sudoedit /etc/restream-analog/secrets.env
   ```

5. Скопируйте и настройте матрицу маршрутов.

   ```bash
   sudo cp config/routes.example.json /etc/restream-analog/routes.json
   sudoedit /etc/restream-analog/routes.json
   ```

6. Проверьте конфигурацию и план процессов.

   ```bash
   sudo python3 -m restream_router check-config \
     --config /etc/restream-analog/routes.json \
     --env-file /etc/restream-analog/secrets.env

   sudo python3 -m restream_router print-plan \
     --config /etc/restream-analog/routes.json \
     --env-file /etc/restream-analog/secrets.env
   ```

7. Запустите службу.

   ```bash
   sudo systemctl start restream-router.service
   sudo systemctl status restream-router.service
   ```

Для автозапуска после перезагрузки:

```bash
sudo systemctl enable restream-router.service
```

## Настройка OBS

Для входа с идентификатором `obs-main` укажите в OBS:

- **Service:** Custom.
- **Server:** `rtmp://HOST:1935/in/obs-main`
- **Stream Key:** пусто.

Если для входа включена аутентификация, передайте учётные данные параметрами URL:

```text
rtmp://HOST:1935/in/obs-main?user=${RTMP_PUBLISH_USER}&pass=${RTMP_PUBLISH_PASS}
```

Не добавляйте реальные пароли, stream keys или полные URL платформ в репозиторий, историю shell или скриншоты.

Рекомендуемые параметры OBS:

- Видео: H.264/AVC.
- Rate Control: CBR.
- Keyframe Interval: `2 s`.
- Базовый ориентир: `1920x1080`, `30 FPS`.
- Аудио: AAC, `48 kHz`, stereo.
- Битрейт выбирайте по самым строгим требованиям подключённых платформ и запасу исходящего канала.

Для вертикального входа используйте отдельный профиль OBS или второй экземпляр OBS:

```text
rtmp://HOST:1935/in/obs-vertical
```

## Матрица маршрутов

Конфигурация находится в JSON-файле, обычно `/etc/restream-analog/routes.json`.

Пример:

```json
{
  "paths": {
    "log_dir": "/var/log/restream-analog",
    "state_dir": "/var/lib/restream-analog"
  },
  "binaries": {
    "ffmpeg": "/usr/bin/ffmpeg",
    "mediamtx": "/opt/restream-analog/bin/mediamtx"
  },
  "network": {
    "rtmp_bind": "0.0.0.0",
    "rtmp_port": 1935,
    "api_port": 9997,
    "srt_port": 8890
  },
  "panel": {
    "bind": "127.0.0.1",
    "port": 8787
  },
  "video": {
    "fps": 30,
    "bitrate": "6000k",
    "audio_bitrate": "128k"
  },
  "fallback": {
    "image": null,
    "color": "black"
  },
  "inputs": [
    {
      "id": "obs-main",
      "profile": "horizontal",
      "allowlist": ["203.0.113.10/32"],
      "auth": {
        "user_env": "RTMP_PUBLISH_USER",
        "pass_env": "RTMP_PUBLISH_PASS"
      },
      "srt": false
    }
  ],
  "outputs": [
    {
      "id": "platform-a",
      "enabled": true,
      "url_env": "PLATFORM_A_URL"
    },
    {
      "id": "platform-b",
      "enabled": true,
      "url_env": "PLATFORM_B_URL"
    }
  ],
  "routes": [
    {
      "input": "obs-main",
      "outputs": ["platform-a", "platform-b"]
    }
  ]
}
```

Полные URL назначений задаются только в `/etc/restream-analog/secrets.env`:

```dotenv
RTMP_PUBLISH_USER=publisher
RTMP_PUBLISH_PASS=${CHANGE_ME}
PLATFORM_A_URL=${PLATFORM_A_RTMP_URL}
PLATFORM_B_URL=${PLATFORM_B_RTMP_URL}
```

### Добавить вход

1. Добавьте объект в `inputs` с уникальным `id`.
2. Укажите `profile`: `horizontal` или `vertical`.
3. Ограничьте `allowlist` адресом OBS, например `203.0.113.10/32`.
4. Добавьте маршрут для нового входа в `routes`.
5. Проверьте конфигурацию и перезапустите службу.

### Добавить выход

1. Добавьте объект в `outputs` с уникальным `id` и `url_env`.
2. Добавьте переменную URL в `/etc/restream-analog/secrets.env`.
3. Включите выход через `"enabled": true`.
4. Добавьте идентификатор выхода в `routes[].outputs`.
5. Проверьте конфигурацию и перезапустите службу.

Подробный формат: [docs/routing-matrix.md](docs/routing-matrix.md).

## Панель управления

Панель по умолчанию доступна только локально:

```text
http://127.0.0.1:8787
```

Она показывает таблицы входов, выходов и маршрутов со статусами. Для процессов и потоков доступны текущие режимы, uptime, входящий и исходящий kbps, fps, число рестартов и последняя ошибка. Данные обновляются на месте без ручной перезагрузки страницы.

Через панель доступны действия:

- старт, остановка и рестарт всего роутера;
- старт, остановка и рестарт одного входа;
- старт, остановка и рестарт одного выхода;
- перечитывание конфигурации без необходимости искать нужный процесс вручную.

Панель намеренно привязана к `127.0.0.1`. Токен хранится в `state/panel.token`; проверяется заголовок Host, а ключи, URL и другие секретные значения маскируются в интерфейсе, статусе и логах.

Для доступа к панели на удалённом сервере используйте SSH-туннель, а не публикуйте порт в интернет:

```bash
ssh -L 8787:127.0.0.1:8787 user@server
```

После подключения откройте `http://127.0.0.1:8787` в локальном браузере.

## Эксплуатация

Логи процессов:

```bash
sudo ls -lah /var/log/restream-analog
sudo tail -f /var/log/restream-analog/supervisor.log
sudo tail -f /var/log/restream-analog/output--platform-a.log
```

В именах логов символ `:` заменяется на `--`.

Статус роутера:

```bash
sudo cat /var/lib/restream-analog/status.json
```

Пример:

```json
{
  "updated_at": "2025-01-01T00:00:00Z",
  "inputs": {
    "obs-main": "live",
    "obs-vertical": "fallback"
  },
  "processes": {
    "mediamtx": 1200,
    "output:obs-main:platform-a": 1204
  }
}
```

Проверка здоровья:

```bash
sudo deploy/healthcheck.sh
sudo systemctl status restream-healthcheck.timer
```

Журнал systemd:

```bash
sudo journalctl -u restream-router.service -f
sudo journalctl -u restream-router.service --since "30 minutes ago"
```

## CLI

Основные команды:

```bash
python3 -m restream_router status
python3 -m restream_router control ACTION TARGET
```

`status` выводит текущее состояние роутера, входов, выходов, процессов и ошибок. `control` выполняет действие над выбранной целью.

Поддерживаемые цели:

```text
all
input:<id>
output:<input>:<output>
mediamtx
```

Примеры:

```bash
python3 -m restream_router control restart all
python3 -m restream_router control restart input:obs-main
python3 -m restream_router control stop output:obs-main:platform-a
python3 -m restream_router control start output:obs-main:platform-a
python3 -m restream_router control restart mediamtx
python3 -m restream_router control reload all
```

Также доступны команды запуска, проверки и рендеринга конфигурации:

```bash
python3 -m restream_router run --config config/routes.example.json --env-file config/secrets.env.example
python3 -m restream_router check-config --config config/routes.example.json --env-file config/secrets.env.example
python3 -m restream_router render-mediamtx --config config/routes.example.json --env-file config/secrets.env.example
python3 -m restream_router print-plan --config config/routes.example.json --env-file config/secrets.env.example
```

Файл `--env-file` имеет формат `KEY=VALUE`; пустые строки и строки, начинающиеся с `#`, игнорируются. Переменные окружения процесса также учитываются и могут переопределять значения из env-файла.

## Безопасность

- Ограничивайте RTMP-публикацию через обязательный `allowlist`; не используйте широкие сети без необходимости.
- Включайте RTMP-аутентификацию для внешних источников.
- Используйте SRT только при необходимости и ограничивайте доступ firewall-правилами.
- Храните секреты только в `/etc/restream-analog/secrets.env` с правами `0600`.
- Не добавляйте секреты в `routes.json`, тесты, issue, CI-логи или shell history.
- Используйте `gitleaks` и pre-commit перед публикацией изменений.
- API MediaMTX должен быть доступен только локально или через защищённый административный контур.
- Панель управления должна оставаться на `127.0.0.1`; для удалённого доступа используйте SSH-туннель.
- Перед эфиром проверяйте правила платформ и разрешённость параллельной трансляции для вашего аккаунта.

Проверка утечек:

```bash
gitleaks detect --source . --no-git
pre-commit run --all-files
```

## Разработка

Проверка unit-тестов:

```bash
pytest
```

Проверка форматирования и статических правил:

```bash
tests/lint.sh
```

Smoke-тест с локальным бинарником MediaMTX:

```bash
MEDIAMTX_BIN=/path/to/mediamtx tests/smoke/smoke.sh
```

## Структура каталогов

```text
config/                 Примеры routes.json и secrets.env
deploy/                 Установка, systemd, logrotate, healthcheck
docs/                   Архитектура, эксплуатация, матрица маршрутов
restream_router/        Python CLI, конфигурация, supervisor, MediaMTX renderer
tests/                  Unit-, lint- и smoke-тесты
windows/                Отдельный Windows-режим и совместимые скрипты
```

## Windows

Windows-режим поддерживается отдельно и не использует Linux-службы systemd. Инструкции и ограничения находятся в [windows/README.md](windows/README.md).

### Windows: запуск без окон

Для Windows v2 используйте скрипты в `windows/router-v2/`:

```text
windows/router-v2/start.bat
windows/router-v2/stop.bat
windows/router-v2/restart.bat
windows/router-v2/panel.bat
windows/router-v2/status.bat
```

`start.bat` запускает роутер без видимых консольных окон. Дочерние процессы FFmpeg также создаются без консольных окон, а все процессы роутера помещаются в Windows Job Object. Поэтому остановка или рестарт роутера корректно завершает дочерние FFmpeg-процессы и не оставляет фоновые публикации.

`panel.bat` открывает или выводит адрес локальной панели, а `status.bat` показывает текущее состояние без необходимости искать процессы в Диспетчере задач.

## Лицензия

TBD (решение владельца)
