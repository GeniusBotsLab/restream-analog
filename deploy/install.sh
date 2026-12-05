#!/usr/bin/env bash
# Установка выполняется только с --apply. По умолчанию скрипт ничего не меняет.
set -Eeuo pipefail

INSTALL_DIR=/opt/restream-analog
CONFIG_DIR=/etc/restream-analog
SERVICE_NAME=restream-router.service
HEALTHCHECK_SERVICE_NAME=restream-healthcheck.service
HEALTHCHECK_TIMER_NAME=restream-healthcheck.timer
MEDIAMTX_VERSION="${MEDIAMTX_VERSION:-v1.22.1}"
SSH_PORT="${SSH_PORT:-}"
SSH_PORT_CONFIRMED="${SSH_PORT_CONFIRMED:-}"
APPLY=false
START=false
ENABLE_FIREWALL=false
SSH_PORT_FLAG=false

usage() {
    cat <<'EOF'
Использование: sudo deploy/install.sh [--apply] [--start] [--enable-firewall] [--ssh-port N]

  --apply            выполнить установку; без этого флага показывается план действий
  --start             после установки запустить сервис и healthcheck timer (требует --apply)
  --enable-firewall   включить UFW после добавления SSH и сервисных правил (требует --apply)
  --ssh-port N        явно указать TCP-порт SSH для UFW

Переменная MEDIAMTX_VERSION задаёт версию MediaMTX, например v1.22.1.
SSH-порты по умолчанию определяются через sshd -T, затем через /etc/ssh/sshd_config,
иначе используется порт 22.

Для --enable-firewall необходимо подтвердить найденные SSH-порты:
  SSH_PORT_CONFIRMED=yes
или явно передать:
  --ssh-port N

Переменная SSH_PORT поддерживается для обратной совместимости, но при
--enable-firewall всё равно требует SSH_PORT_CONFIRMED=yes.
EOF
}

validate_port() {
    local port=$1
    local port_number

    if [[ ! "$port" =~ ^[0-9]+$ ]]; then
        printf 'Некорректный SSH-порт: %s\n' "$port" >&2
        return 1
    fi

    port_number=$((10#$port))
    if ((port_number < 1 || port_number > 65535)); then
        printf 'SSH-порт должен быть в диапазоне 1-65535: %s\n' "$port" >&2
        return 1
    fi
}

while (($# > 0)); do
    case "$1" in
        --apply)
            APPLY=true
            ;;
        --start)
            START=true
            ;;
        --enable-firewall)
            ENABLE_FIREWALL=true
            ;;
        --ssh-port)
            if (($# < 2)); then
                printf '%s\n' '--ssh-port требует номер порта.' >&2
                exit 2
            fi
            SSH_PORT=$2
            SSH_PORT_FLAG=true
            shift
            ;;
        --help|-h)
            usage
            exit 0
            ;;
        *)
            printf 'Неизвестный аргумент: %s\n' "$1" >&2
            usage >&2
            exit 2
            ;;
    esac
    shift
done

if [[ "$START" == true && "$APPLY" != true ]]; then
    printf '%s\n' '--start можно использовать только вместе с --apply.' >&2
    exit 2
fi

if [[ "$ENABLE_FIREWALL" == true && "$APPLY" != true ]]; then
    printf '%s\n' '--enable-firewall можно использовать только вместе с --apply.' >&2
    exit 2
fi

if [[ ! "$MEDIAMTX_VERSION" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    printf 'Некорректная версия MediaMTX: %s\n' "$MEDIAMTX_VERSION" >&2
    exit 2
fi

if [[ -n "$SSH_PORT" ]]; then
    validate_port "$SSH_PORT" || exit 2
fi

if [[ -n "$SSH_PORT_CONFIRMED" && "$SSH_PORT_CONFIRMED" != yes ]]; then
    printf 'SSH_PORT_CONFIRMED должен иметь значение yes, получено: %s\n' \
        "$SSH_PORT_CONFIRMED" >&2
    exit 2
fi

detect_ssh_ports() {
    local detected_port
    local -A seen_ports=()

    if command -v sshd >/dev/null 2>&1; then
        while IFS= read -r detected_port; do
            if [[ -n "$detected_port" ]] && validate_port "$detected_port"; then
                if [[ -z "${seen_ports[$detected_port]:-}" ]]; then
                    seen_ports["$detected_port"]=1
                    printf '%s\n' "$detected_port"
                fi
            fi
        done < <(sshd -T 2>/dev/null | awk '/^port / {print $2}')
    fi

    if ((${#seen_ports[@]} == 0)) && [[ -f /etc/ssh/sshd_config ]]; then
        while IFS= read -r detected_port; do
            if [[ -n "$detected_port" ]] && validate_port "$detected_port"; then
                if [[ -z "${seen_ports[$detected_port]:-}" ]]; then
                    seen_ports["$detected_port"]=1
                    printf '%s\n' "$detected_port"
                fi
            fi
        done < <(
            awk '
                /^[[:space:]]*#/ {
                    next
                }
                tolower($1) == "port" {
                    print $2
                }
            ' /etc/ssh/sshd_config
        )
    fi

    if ((${#seen_ports[@]} == 0)); then
        printf '%s\n' 22
    fi
}

readarray -t detected_ssh_ports < <(detect_ssh_ports)

if [[ -n "$SSH_PORT" ]]; then
    ssh_ports=("$SSH_PORT")
else
    ssh_ports=("${detected_ssh_ports[@]}")
fi

for ssh_port in "${ssh_ports[@]}"; do
    validate_port "$ssh_port" || exit 2
done

if [[ "$ENABLE_FIREWALL" == true ]] &&
    [[ "$SSH_PORT_FLAG" != true && "$SSH_PORT_CONFIRMED" != yes ]]; then
    printf '%s\n' \
        'Отказ включать UFW: подтвердите SSH-порты через SSH_PORT_CONFIRMED=yes или --ssh-port N.' >&2
    printf 'Найденные SSH-порты: %s\n' "$(IFS=,; printf '%s' "${ssh_ports[*]}")" >&2
    exit 2
fi

REPO_ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
SOURCE_CONFIG="$REPO_ROOT/config/routes.example.json"
SOURCE_SECRETS="$REPO_ROOT/config/secrets.env.example"
SOURCE_ROUTER_SERVICE="$REPO_ROOT/deploy/systemd/$SERVICE_NAME"
SOURCE_HEALTHCHECK_SERVICE="$REPO_ROOT/deploy/systemd/$HEALTHCHECK_SERVICE_NAME"
SOURCE_HEALTHCHECK_TIMER="$REPO_ROOT/deploy/systemd/$HEALTHCHECK_TIMER_NAME"
SOURCE_LOGROTATE="$REPO_ROOT/deploy/logrotate/restream-analog"

required_files=(
    "$SOURCE_CONFIG"
    "$SOURCE_SECRETS"
    "$SOURCE_ROUTER_SERVICE"
    "$SOURCE_HEALTHCHECK_SERVICE"
    "$SOURCE_HEALTHCHECK_TIMER"
    "$SOURCE_LOGROTATE"
)

for required_file in "${required_files[@]}"; do
    if [[ ! -f "$required_file" ]]; then
        printf 'В репозитории отсутствует обязательный файл: %s\n' "$required_file" >&2
        exit 1
    fi
done

run() {
    printf '+'
    printf ' %q' "$@"
    printf '\n'
    if [[ "$APPLY" == true ]]; then
        "$@"
    fi
}

if [[ "$APPLY" == true && "$EUID" -ne 0 ]]; then
    printf 'Для --apply скрипт нужно запускать от root.\n' >&2
    exit 1
fi

case "$(uname -m)" in
    x86_64)
        mediamtx_arch=amd64
        ;;
    aarch64|arm64)
        mediamtx_arch=arm64v8
        ;;
    *)
        printf 'Неподдерживаемая архитектура: %s\n' "$(uname -m)" >&2
        exit 1
        ;;
esac

archive_name="mediamtx_${MEDIAMTX_VERSION}_linux_${mediamtx_arch}.tar.gz"
release_api="https://api.github.com/repos/bluenviron/mediamtx/releases/tags/${MEDIAMTX_VERSION}"

printf 'Режим: %s\n' "$([[ "$APPLY" == true ]] && printf 'установка' || printf 'DRY-RUN')"
printf 'MediaMTX: %s (%s)\n' "$MEDIAMTX_VERSION" "$mediamtx_arch"
printf 'SSH-порты для UFW: %s\n' "$(IFS=,; printf '%s' "${ssh_ports[*]}")"

if [[ "$ENABLE_FIREWALL" == true ]]; then
    printf 'Подтверждённые SSH-порты для включения UFW: %s\n' \
        "$(IFS=,; printf '%s' "${ssh_ports[*]}")"
fi

run apt-get update
run apt-get install -y --no-install-recommends \
    ca-certificates curl ffmpeg python3 rsync ufw

if [[ "$APPLY" == true ]] && ! id restream >/dev/null 2>&1; then
    run useradd --system --home-dir "$INSTALL_DIR" --shell /usr/sbin/nologin restream
fi

run install -d -o root -g root -m 0755 "$INSTALL_DIR"
run install -d -o root -g root -m 0755 "$INSTALL_DIR/bin"
run install -d -o root -g restream -m 0750 "$CONFIG_DIR"

if [[ "$REPO_ROOT" != "$INSTALL_DIR" ]]; then
    run rsync -a --delete \
        --exclude /.git/ \
        --exclude /.github/ \
        --exclude /.venv/ \
        --exclude /__pycache__/ \
        --exclude /.pytest_cache/ \
        --exclude /.ruff_cache/ \
        --exclude /.router-state/ \
        --exclude /state/ \
        --exclude /bin/ \
        --exclude /downloads/ \
        --exclude /config/routes.json \
        --exclude /config/secrets.env \
        --exclude /mediamtx.runtime.yml \
        --exclude '*.log' \
        --include '*.env.example' \
        --exclude '*.env' \
        "$REPO_ROOT/" "$INSTALL_DIR/"
else
    printf '+ исходный каталог уже является %s; rsync пропущен\n' "$INSTALL_DIR"
fi

run chown -R root:root "$INSTALL_DIR"
run find "$INSTALL_DIR" -type d -exec chmod 0755 {} +
run find "$INSTALL_DIR" -type f -name '*.sh' -exec chmod 0755 {} +
run chmod 0755 "$INSTALL_DIR/deploy/install.sh"

if [[ "$APPLY" == true ]]; then
    tmpdir=$(mktemp -d)
    trap 'rm -rf "$tmpdir"' EXIT

    release_json="$tmpdir/release.json"
    curl -fsSL "$release_api" -o "$release_json"

    readarray -t release_assets < <(
        python3 - "$release_json" "$archive_name" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    release = json.load(handle)

archive_name = sys.argv[2]
archive_url = ""
checksum_url = ""

for asset in release.get("assets", []):
    name = asset.get("name", "")
    url = asset.get("browser_download_url", "")
    if name == archive_name:
        archive_url = url
    if name in ("checksums.sha256", "checksums.txt", "sha256sums.txt"):
        checksum_url = url

if not archive_url or not checksum_url:
    raise SystemExit("В релизе не найден архив MediaMTX или файл checksums.")

print(archive_url)
print(checksum_url)
PY
    )

    if ((${#release_assets[@]} != 2)); then
        printf 'Не удалось получить ссылки на файлы MediaMTX.\n' >&2
        exit 1
    fi

    curl -fsSL "${release_assets[0]}" -o "$tmpdir/$archive_name"
    curl -fsSL "${release_assets[1]}" -o "$tmpdir/checksums"

    expected_sum=$(
        awk -v archive="$archive_name" '
            $NF == archive || $NF == "*" archive {
                print $1
                exit
            }
        ' "$tmpdir/checksums"
    )

    if [[ ! "$expected_sum" =~ ^[A-Fa-f0-9]{64}$ ]]; then
        printf 'В checksums не найдена SHA-256 для %s.\n' "$archive_name" >&2
        exit 1
    fi

    printf '%s  %s\n' "$expected_sum" "$tmpdir/$archive_name" | sha256sum --check --status
    tar -xzf "$tmpdir/$archive_name" -C "$tmpdir"
    install -o root -g root -m 0755 "$tmpdir/mediamtx" "$INSTALL_DIR/bin/mediamtx"
    install -o root -g root -m 0755 /usr/bin/ffmpeg "$INSTALL_DIR/bin/ffmpeg"
else
    printf '+ скачать %s и проверить SHA-256 из checksums релиза\n' "$archive_name"
    printf '+ установить MediaMTX в %s/bin/mediamtx\n' "$INSTALL_DIR"
    printf '+ установить /usr/bin/ffmpeg в %s/bin/ffmpeg\n' "$INSTALL_DIR"
fi

if [[ ! -f "$CONFIG_DIR/routes.json" ]]; then
    run install -o root -g restream -m 0640 "$SOURCE_CONFIG" "$CONFIG_DIR/routes.json"
else
    run chown root:restream "$CONFIG_DIR/routes.json"
    run chmod 0640 "$CONFIG_DIR/routes.json"
fi

if [[ ! -f "$CONFIG_DIR/secrets.env" ]]; then
    run install -o restream -g restream -m 0600 "$SOURCE_SECRETS" "$CONFIG_DIR/secrets.env"
else
    run chown restream:restream "$CONFIG_DIR/secrets.env"
    run chmod 0600 "$CONFIG_DIR/secrets.env"
fi

run install -o root -g root -m 0644 \
    "$SOURCE_ROUTER_SERVICE" \
    "/etc/systemd/system/$SERVICE_NAME"
run install -o root -g root -m 0644 \
    "$SOURCE_HEALTHCHECK_SERVICE" \
    "/etc/systemd/system/$HEALTHCHECK_SERVICE_NAME"
run install -o root -g root -m 0644 \
    "$SOURCE_HEALTHCHECK_TIMER" \
    "/etc/systemd/system/$HEALTHCHECK_TIMER_NAME"
run install -d -o root -g root -m 0755 /etc/logrotate.d
run install -o root -g root -m 0644 \
    "$SOURCE_LOGROTATE" \
    /etc/logrotate.d/restream-analog

firewall_config="$CONFIG_DIR/routes.json"
if [[ "$APPLY" != true && ! -f "$firewall_config" ]]; then
    firewall_config="$SOURCE_CONFIG"
fi

readarray -t firewall_data < <(
    python3 - "$firewall_config" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    config = json.load(handle)

network = config.get("network", {})
port = network.get("rtmp_port", 1935)
srt_port = network.get("srt_port", 8890)
allowlist = set()
has_srt = False

for input_config in config.get("inputs", []):
    allowlist.update(input_config.get("allowlist", []))
    has_srt = has_srt or bool(input_config.get("srt", False))

print(f"RTMP_PORT={port}")
print(f"SRT_PORT={srt_port}")
print(f"HAS_SRT={int(has_srt)}")
for cidr in sorted(allowlist):
    print(f"CIDR={cidr}")
PY
)

rtmp_port=
srt_port=
has_srt=false
allowlist=()

for item in "${firewall_data[@]}"; do
    case "$item" in
        RTMP_PORT=*)
            rtmp_port=${item#RTMP_PORT=}
            ;;
        SRT_PORT=*)
            srt_port=${item#SRT_PORT=}
            ;;
        HAS_SRT=1)
            has_srt=true
            ;;
        CIDR=*)
            allowlist+=("${item#CIDR=}")
            ;;
    esac
done

if [[ -z "$rtmp_port" || -z "$srt_port" ]]; then
    printf 'Не удалось прочитать сетевые параметры routes.json.\n' >&2
    exit 1
fi

ufw_active=false
if [[ "$APPLY" == true ]]; then
    if ufw status | grep -q '^Status: active$'; then
        ufw_active=true
        printf '%s\n' \
            'UFW уже активен: существующая default policy не будет изменена.' >&2
    else
        printf '%s\n' \
            'UFW сейчас неактивен. Он будет включён только с --enable-firewall.' >&2
    fi
else
    printf '%s\n' \
        'DRY-RUN: при --apply будет проверено состояние UFW; default deny будет задан только для неактивного UFW вместе с --enable-firewall.' >&2
fi

for ssh_port in "${ssh_ports[@]}"; do
    run ufw allow "${ssh_port}/tcp"
done

for cidr in "${allowlist[@]}"; do
    run ufw allow from "$cidr" to any port "$rtmp_port" proto tcp
    if [[ "$has_srt" == true ]]; then
        run ufw allow from "$cidr" to any port "$srt_port" proto udp
    fi
done

if ((${#allowlist[@]} == 0)); then
    printf 'Предупреждение: allowlist пуст; правила UFW для входящих RTMP/SRT не добавлены.\n' >&2
fi

if [[ "$ENABLE_FIREWALL" == true ]]; then
    if [[ "$APPLY" == true && "$ufw_active" == false ]]; then
        printf '%s\n' \
            'Внимание: UFW будет включён с политикой deny для входящих соединений. SSH-разрешения добавлены до включения firewall.' >&2
        run ufw default deny incoming
        run ufw --force enable
    elif [[ "$APPLY" == true ]]; then
        printf '%s\n' \
            'UFW уже активен: добавлены только allow-правила, default policy не изменялась.' >&2
    else
        printf '%s\n' \
            'DRY-RUN: если UFW неактивен, будут выполнены ufw default deny incoming и ufw --force enable; для активного UFW добавятся только allow-правила.' >&2
    fi
elif [[ "$APPLY" != true ]]; then
    printf '%s\n' \
        'DRY-RUN: UFW не будет включён без --enable-firewall.' >&2
elif [[ "$ufw_active" == false ]]; then
    printf '%s\n' \
        'UFW остаётся неактивным. После проверки правил включите его повторным запуском с --apply --enable-firewall.' >&2
fi

run systemctl daemon-reload
run systemctl enable "$SERVICE_NAME"

if [[ "$START" == true ]]; then
    run systemctl start "$SERVICE_NAME"
    run systemctl enable --now "$HEALTHCHECK_TIMER_NAME"
else
    run systemctl enable "$HEALTHCHECK_TIMER_NAME"
fi

printf '%s\n' 'Готово. Заполните /etc/restream-analog/secrets.env без публикации файла в Git.'
printf '%s\n' 'Проверьте allowlist в /etc/restream-analog/routes.json и затем перезапустите сервис.'
