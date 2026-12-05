# Эксплуатация

## Деплой-чек-лист

Перед первым запуском:

- [ ] Сервер обновлён, доступ по SSH ограничен.
- [ ] Установлены Python 3, FFmpeg и необходимые системные зависимости.
- [ ] Выполнен `sudo deploy/install.sh` и проверен dry-run.
- [ ] Установка выполнена только после проверки: `sudo deploy/install.sh --apply`.
- [ ] `/etc/restream-analog/secrets.env` создан с правами `0600`.
- [ ] В `routes.json` заданы только тестовые IP-адреса в примерах; в рабочем файле указан актуальный CIDR OBS.
- [ ] Для каждого включённого `outputs[].url_env` есть значение в env-файле или окружении службы.
- [ ] Конфигурация прошла `check-config`.
- [ ] Вывод `print-plan` соответствует ожидаемой матрице.
- [ ] Firewall разрешает RTMP только адресам OBS или VPN-подсети.
- [ ] API MediaMTX не опубликован в интернет.
- [ ] Проверены CPU, RAM, свободное место и исходящая полоса.
- [ ] Выполнен приватный тест на каждой целевой платформе.
- [ ] Включены `restream-router.service` и healthcheck timer.

Команды проверки:

```bash
sudo python3 -m restream_router check-config \
  --config /etc/restream-analog/routes.json \
  --env-file /etc/restream-analog/secrets.env

sudo python3 -m restream_router print-plan \
  --config /etc/restream-analog/routes.json \
  --env-file /etc/restream-analog/secrets.env

sudo systemctl enable --now restream-router.service
sudo systemctl enable --now restream-healthcheck.timer
```

## Контролируемый тест обрыва входа

Проводите тест на приватных эфирах или тестовых назначениях.

1. Убедитесь, что вход опубликован из OBS и имеет состояние `live`.

   ```bash
   sudo cat /var/lib/restream-analog/status.json
   ```

2. Убедитесь, что целевые площадки принимают поток.

3. Остановите трансляцию в OBS на 15–60 секунд.

4. На сервере наблюдайте за статусом и логами:

   ```bash
   sudo watch -n 1 cat /var/lib/restream-analog/status.json
   sudo tail -f /var/log/restream-analog/supervisor.log
   ```

5. Ожидаемое состояние:
   - вход меняется с `live` на `fallback`;
   - output worker-процессы остаются запущенными;
   - на платформах продолжается эфир с fallback-изображением или цветом;
   - в логах нет массового завершения output-процессов.

6. Возобновите трансляцию в OBS.

7. Ожидаемое состояние:
   - вход возвращается в `live`;
   - выходы продолжают использовать те же процессы либо корректно восстанавливаются независимо;
   - платформа не создаёт новую сессию из-за одной только паузы OBS.

8. Зафиксируйте результаты: длительность обрыва, состояние платформ, CPU, ошибки FFmpeg и MediaMTX.

## Панель при инциденте

Откройте панель локально по адресу `http://127.0.0.1:8787`. На удалённом сервере подключайтесь через SSH-туннель:

```bash
ssh -L 8787:127.0.0.1:8787 user@server
```

При инциденте в первую очередь проверьте:

- режим входа: `LIVE` означает получение потока от источника, `ЗАСТАВКА` означает работу fallback;
- входящий kbps: нулевой или нестабильный показатель при ожидаемом эфире указывает на проблему источника, сети или ingest;
- состояние каждого выхода и поле `last_error`;
- число рестартов конкретного feeder, program-энкодера или output worker;
- uptime процесса, исходящий kbps и fps для проблемного маршрута.

Не перезапускайте весь роутер, если проблема относится к одной платформе. Сначала перезапустите только нужный выход, например через панель или CLI:

```bash
python3 -m restream_router control restart output:obs-main:platform-a
```

После изменения `routes.json` сначала проверьте конфигурацию, затем перечитайте её через панель или выполните reload:

```bash
sudo python3 -m restream_router check-config \
  --config /etc/restream-analog/routes.json \
  --env-file /etc/restream-analog/secrets.env

python3 -m restream_router control reload all
```

Для подробностей используйте логи в `log_dir`, обычно `/var/log/restream-analog`, и снимок состояния `state_dir/status.json`, обычно `/var/lib/restream-analog/status.json`. Не отправляйте логи третьим лицам без проверки маскировки URL, токенов и ключей.

## Повседневные команды

Статус службы:

```bash
sudo systemctl status restream-router.service
```

Журнал службы:

```bash
sudo journalctl -u restream-router.service -f
```

Логи компонентов:

```bash
sudo find /var/log/restream-analog -maxdepth 1 -type f -printf '%f\n'
sudo tail -f /var/log/restream-analog/mediamtx.log
sudo tail -f /var/log/restream-analog/supervisor.log
```

Проверка healthcheck:

```bash
sudo deploy/healthcheck.sh
sudo systemctl status restream-healthcheck.service
sudo systemctl list-timers restream-healthcheck.timer
```

Безопасный перезапуск после изменения конфигурации:

```bash
sudo python3 -m restream_router check-config \
  --config /etc/restream-analog/routes.json \
  --env-file /etc/restream-analog/secrets.env

sudo systemctl restart restream-router.service
sudo systemctl status restream-router.service
```

## Траблшутинг

### Вход не становится `live`

Проверьте:

1. OBS публикует в правильный путь:

   ```text
   rtmp://HOST:1935/in/<input-id>
   ```

2. `input-id` совпадает с `inputs[].id`.
3. RTMP-порт доступен с адреса OBS.
4. IP OBS входит в `allowlist`.
5. Если включён auth, URL OBS содержит корректные `user` и `pass`.
6. MediaMTX запущен и слушает ожидаемый адрес и порт.
7. Входной кодек поддерживается вашим FFmpeg и выбранными платформами.

Команды:

```bash
sudo journalctl -u restream-router.service --since "15 minutes ago"
sudo tail -n 200 /var/log/restream-analog/mediamtx.log
sudo cat /var/lib/restream-analog/status.json
```

### Выход находится в backoff

Backoff означает, что конкретная платформа временно отклонила публикацию или сетевое соединение не удалось.

Проверьте:

- переменная `url_env` существует в `/etc/restream-analog/secrets.env`;
- URL не содержит пробелов, лишних кавычек или устаревшего ключа;
- выход включён через `"enabled": true`;
- платформа разрешает текущую трансляцию;
- кодек, аудио, FPS и битрейт соответствуют требованиям назначения;
- сервер имеет достаточную исходящую полосу;
- в логе конкретного output worker нет ошибок TLS, DNS, авторизации или codec negotiation.

Пример поиска логов:

```bash
sudo grep -RinE "error|failed|403|404|408|429|5[0-9]{2}" /var/log/restream-analog
```

Не отключайте остальные выходы для исправления одного назначения: worker-изоляция рассчитана именно на независимое восстановление.

### API возвращает 401

Причины:

- API MediaMTX защищён учётными данными;
- router использует неверные значения API-аутентификации;
- API доступен через reverse proxy с дополнительной авторизацией;
- конфигурация MediaMTX и router не совпадают.

Проверьте с сервера, не раскрывая секреты:

```bash
sudo journalctl -u restream-router.service --since "10 minutes ago" | tail -n 200
sudo tail -n 200 /var/log/restream-analog/mediamtx.log
```

Не публикуйте API MediaMTX наружу только ради диагностики. Исправьте локальную конфигурацию или используйте защищённый административный доступ.

### OBS перестал подключаться после смены IP

Если OBS использует динамический IP, его адрес может перестать соответствовать `allowlist`.

Действия:

1. Подтвердите новый внешний IP OBS через доверенный канал.
2. Обновите рабочий `routes.json`.
3. Ограничьте правило точным CIDR, например `203.0.113.25/32`.
4. Проверьте конфигурацию.
5. Перезапустите службу.

```bash
sudoedit /etc/restream-analog/routes.json
sudo python3 -m restream_router check-config \
  --config /etc/restream-analog/routes.json \
  --env-file /etc/restream-analog/secrets.env
sudo systemctl restart restream-router.service
```

Для часто меняющихся адресов предпочтительнее VPN с фиксированной подсетью, а не широкая allowlist.

## Какие логи собирать для диагностики

Перед передачей логов удалите или замаскируйте URL, ключи, токены, заголовки авторизации и персональные данные.

Соберите:

```bash
sudo systemctl status restream-router.service --no-pager
sudo journalctl -u restream-router.service --since "30 minutes ago" --no-pager
sudo cat /var/lib/restream-analog/status.json
sudo find /var/log/restream-analog -maxdepth 1 -type f -printf '%f %s bytes\n'
sudo tail -n 300 /var/log/restream-analog/supervisor.log
sudo tail -n 300 /var/log/restream-analog/mediamtx.log
```

Для проблемного выхода добавьте последние строки соответствующего файла:

```bash
sudo tail -n 300 /var/log/restream-analog/output--INPUT--OUTPUT.log
```

Также полезны:

- версия ОС;
- версия FFmpeg;
- версия MediaMTX;
- версия коммита проекта;
- обезличенный фрагмент `routes.json`;
- время начала и окончания проблемы в UTC;
- состояние OBS и платформы в момент ошибки;
- загрузка CPU, RAM и сети.
