# Матрица маршрутов

Этот документ описывает формат маршрутизации `restream-analog` и заменяет прежний файл `STREAM_MATRIX.md`.

## Принцип

Конфигурация разделяет три сущности:

- **input** — входящий поток от OBS или другого RTMP/SRT-источника;
- **output** — целевая платформа с URL, который хранится в env-файле;
- **route** — связь одного входа с одним или несколькими выходами.

Один вход может быть направлен на любое число выходов. Несколько входов работают независимо.

```text
input obs-main ─────┬── output platform-a
                    ├── output platform-b
                    └── output platform-c

input obs-vertical ─┬── output platform-a-vertical
                    └── output platform-b-vertical
```

## Формат конфигурации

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
  "video": {
    "fps": 30,
    "bitrate": "6000k",
    "audio_bitrate": "128k"
  },
  "fallback": {
    "image": null,
    "color": "black"
  },
  "inputs": [],
  "outputs": [],
  "routes": []
}
```

## Inputs

Каждый объект `inputs[]` описывает один принимаемый поток.

```json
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
```

Поля:

| Поле | Значение |
| --- | --- |
| `id` | Уникальный идентификатор входа. |
| `profile` | Только `horizontal` или `vertical`. |
| `allowlist` | Список CIDR-адресов, которым разрешена публикация. |
| `auth` | Объект с именами env-переменных или `null`. |
| `auth.user_env` | Имя переменной логина RTMP. |
| `auth.pass_env` | Имя переменной пароля RTMP. |
| `srt` | `true`, если для входа разрешён SRT. |

RTMP-путь строится так:

```text
rtmp://HOST:rtmp_port/in/<id>
```

Например:

```text
rtmp://HOST:1935/in/obs-main
```

## Outputs

Каждый объект `outputs[]` описывает одно назначение.

```json
{
  "id": "platform-a",
  "enabled": true,
  "url_env": "PLATFORM_A_URL"
}
```

Поля:

| Поле | Значение |
| --- | --- |
| `id` | Уникальный идентификатор выхода. |
| `enabled` | Если `false`, выход не запускается даже при наличии в маршруте. |
| `url_env` | Имя переменной с полным URL назначения. |

Значение URL находится только в env-файле или окружении процесса:

```dotenv
PLATFORM_A_URL=${PLATFORM_A_RTMP_URL}
```

Не помещайте URL с ключом трансляции в JSON, README, тесты или Git.

## Routes

Каждый объект `routes[]` связывает вход с массивом выходов.

```json
{
  "input": "obs-main",
  "outputs": ["platform-a", "platform-b"]
}
```

Требования валидатора:

- `input` должен существовать в `inputs`;
- каждый идентификатор из `outputs` должен существовать в `outputs`;
- идентификаторы входов и выходов должны быть уникальны;
- для включённого выхода должна быть задана переменная `url_env`;
- `profile` должен быть `horizontal` или `vertical`;
- CIDR в `allowlist` должен быть корректным;
- `fallback.image` либо указывает на существующий доступный файл, либо имеет значение `null`.

## Пример: горизонтальный и вертикальный потоки

```json
{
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
    },
    {
      "id": "obs-vertical",
      "profile": "vertical",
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
    },
    {
      "id": "platform-a-vertical",
      "enabled": true,
      "url_env": "PLATFORM_A_VERTICAL_URL"
    }
  ],
  "routes": [
    {
      "input": "obs-main",
      "outputs": ["platform-a", "platform-b"]
    },
    {
      "input": "obs-vertical",
      "outputs": ["platform-a-vertical"]
    }
  ]
}
```

Маршрутизация:

```text
obs-main     → platform-a, platform-b
obs-vertical → platform-a-vertical
```

## Пример: один вход на N платформ

```json
{
  "inputs": [
    {
      "id": "obs-main",
      "profile": "horizontal",
      "allowlist": ["203.0.113.10/32"],
      "auth": null,
      "srt": false
    }
  ],
  "outputs": [
    { "id": "platform-a", "enabled": true, "url_env": "PLATFORM_A_URL" },
    { "id": "platform-b", "enabled": true, "url_env": "PLATFORM_B_URL" },
    { "id": "platform-c", "enabled": true, "url_env": "PLATFORM_C_URL" },
    { "id": "platform-d", "enabled": true, "url_env": "PLATFORM_D_URL" }
  ],
  "routes": [
    {
      "input": "obs-main",
      "outputs": ["platform-a", "platform-b", "platform-c", "platform-d"]
    }
  ]
}
```

```text
obs-main → platform-a
         → platform-b
         → platform-c
         → platform-d
```

## Пример: два независимых входа

```json
{
  "inputs": [
    {
      "id": "studio-a",
      "profile": "horizontal",
      "allowlist": ["203.0.113.10/32"],
      "auth": null,
      "srt": false
    },
    {
      "id": "studio-b",
      "profile": "horizontal",
      "allowlist": ["203.0.113.20/32"],
      "auth": null,
      "srt": true
    }
  ],
  "outputs": [
    { "id": "platform-a", "enabled": true, "url_env": "PLATFORM_A_URL" },
    { "id": "platform-b", "enabled": true, "url_env": "PLATFORM_B_URL" },
    { "id": "platform-c", "enabled": true, "url_env": "PLATFORM_C_URL" }
  ],
  "routes": [
    {
      "input": "studio-a",
      "outputs": ["platform-a", "platform-b"]
    },
    {
      "input": "studio-b",
      "outputs": ["platform-c"]
    }
  ]
}
```

```text
studio-a → platform-a, platform-b
studio-b → platform-c
```

## Порядок изменения матрицы

1. Сделайте резервную копию рабочего `routes.json`.
2. Добавьте или измените `inputs`, `outputs`, `routes`.
3. Добавьте требуемые переменные в `/etc/restream-analog/secrets.env`.
4. Проверьте конфигурацию:

   ```bash
   sudo python3 -m restream_router check-config \
     --config /etc/restream-analog/routes.json \
     --env-file /etc/restream-analog/secrets.env
   ```

5. Проверьте план:

   ```bash
   sudo python3 -m restream_router print-plan \
     --config /etc/restream-analog/routes.json \
     --env-file /etc/restream-analog/secrets.env
   ```

6. Перезапустите службу:

   ```bash
   sudo systemctl restart restream-router.service
   ```

7. Проверьте `status.json`, логи и приём на каждой включённой платформе.

## Состояние маршрутов

Текущий статус входов и процессов хранится в:

```text
state_dir/status.json
```

Структура:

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

Допустимые значения состояния входа:

- `live` — MediaMTX видит активный источник;
- `fallback` — вместо входа используется заставка или цветовой кадр.
