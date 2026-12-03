#!/usr/bin/env bash
# Run as root on Debian/Ubuntu after cloning this repository into /opt/restream-analog.
set -Eeuo pipefail

INSTALL_DIR=/opt/restream-analog
CONFIG_DIR=/etc/restream-analog
ALLOW_UNRESTRICTED=false
[[ "${1:-}" == "--allow-unrestricted" ]] && ALLOW_UNRESTRICTED=true

[[ $EUID -eq 0 ]] || { echo "Run as root." >&2; exit 1; }
[[ -f "${INSTALL_DIR}/mediamtx.yml" ]] || { echo "Expected repository in ${INSTALL_DIR}." >&2; exit 1; }

apt-get update
apt-get install -y --no-install-recommends ca-certificates curl ffmpeg python3 ufw
id restream >/dev/null 2>&1 || useradd --system --home "${INSTALL_DIR}" --shell /usr/sbin/nologin restream

install -d -o root -g restream -m 750 "${CONFIG_DIR}"
if [[ ! -f "${CONFIG_DIR}/secrets.env" ]]; then
  install -o root -g restream -m 640 "${INSTALL_DIR}/linux/secrets.env.example" "${CONFIG_DIR}/secrets.env"
  echo "Edit ${CONFIG_DIR}/secrets.env, then run deploy.sh again." >&2
  exit 2
fi

set -a
# shellcheck disable=SC1090
source "${CONFIG_DIR}/secrets.env"
set +a
if [[ -z "${RTMP_PUBLISH_USER:-}" || -z "${RTMP_PUBLISH_PASS:-}" || "${RTMP_PUBLISH_USER}" == "CHANGE_ME" ]]; then
  echo "Set RTMP publisher credentials in ${CONFIG_DIR}/secrets.env." >&2
  exit 2
fi
if [[ -z "${OBS_ALLOWED_CIDR:-}" && "${ALLOW_UNRESTRICTED}" != true ]]; then
  echo "Set OBS_ALLOWED_CIDR or explicitly use --allow-unrestricted." >&2
  exit 2
fi

case "$(uname -m)" in
  x86_64) asset_suffix=linux_amd64.tar.gz ;;
  aarch64|arm64) asset_suffix=linux_arm64v8.tar.gz ;;
  *) echo "Unsupported architecture." >&2; exit 1 ;;
esac

tmp=$(mktemp -d)
trap 'rm -rf "${tmp}"' EXIT
release_url=$(python3 - "${asset_suffix}" <<'PY'
import json, sys, urllib.request
suffix = sys.argv[1]
data = json.load(urllib.request.urlopen('https://api.github.com/repos/bluenviron/mediamtx/releases/latest'))
for asset in data['assets']:
    if asset['name'].endswith(suffix):
        print(asset['browser_download_url'])
        break
PY
)
[[ -n "${release_url}" ]] || { echo "Could not locate MediaMTX release." >&2; exit 1; }
curl -fsSL "${release_url}" -o "${tmp}/mediamtx.tar.gz"
tar -xzf "${tmp}/mediamtx.tar.gz" -C "${tmp}"

install -d -o root -g root -m 755 "${INSTALL_DIR}/bin"
install -o root -g root -m 755 "${tmp}/mediamtx" "${INSTALL_DIR}/bin/mediamtx"
install -o root -g root -m 755 /usr/bin/ffmpeg "${INSTALL_DIR}/bin/ffmpeg"
install -o root -g restream -m 640 "${INSTALL_DIR}/mediamtx.yml" "${CONFIG_DIR}/mediamtx.yml"
install -o root -g root -m 755 "${INSTALL_DIR}/linux/relay.sh" "${INSTALL_DIR}/linux/relay.sh"
install -o root -g root -m 644 "${INSTALL_DIR}/linux/mediamtx.service" /etc/systemd/system/mediamtx.service
install -o root -g root -m 644 "${INSTALL_DIR}/linux/relay.service" /etc/systemd/system/restream-relay.service
chown -R root:root "${INSTALL_DIR}"
chmod 755 "${INSTALL_DIR}" "${INSTALL_DIR}/bin" "${INSTALL_DIR}/linux"

ufw allow OpenSSH
if [[ -n "${OBS_ALLOWED_CIDR:-}" ]]; then
  ufw allow from "${OBS_ALLOWED_CIDR}" to any port 1935 proto tcp
else
  ufw allow 1935/tcp
fi
ufw --force enable

systemctl daemon-reload
systemctl enable --now mediamtx.service restream-relay.service
systemctl --no-pager --full status mediamtx.service restream-relay.service
