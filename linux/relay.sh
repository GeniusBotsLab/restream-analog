#!/usr/bin/env bash
set -Eeuo pipefail

CONFIG_DIR=/etc/restream-analog
INSTALL_DIR=/opt/restream-analog
ENV_FILE="${CONFIG_DIR}/secrets.env"

if [[ ! -r "${ENV_FILE}" ]]; then
  echo "Missing ${ENV_FILE}" >&2
  exit 1
fi

set -a
# shellcheck disable=SC1090
source "${ENV_FILE}"
set +a

input="rtmp://127.0.0.1:1935/live"
vertical_input="rtmp://127.0.0.1:1935/live2"
outputs=()
for name in YOUTUBE_URL TWITCH_URL KICK_URL FACEBOOK_URL TIKTOK_URL; do
  value="${!name:-}"
  [[ -n "${value}" ]] && outputs+=("[f=flv:onfail=ignore]${value}")
done

if (( ${#outputs[@]} == 0 )); then
  echo "Configure at least one platform destination in ${ENV_FILE}" >&2
  exit 1
fi

# The vertical target is optional; do not make its absence stop the horizontal fanout.
if [[ -n "${YOUTUBE_VERTICAL_URL:-}" ]]; then
  "${INSTALL_DIR}/bin/ffmpeg" -hide_banner -nostdin -i "${vertical_input}" \
    -map 0:v? -map 0:a? -c copy -f flv "${YOUTUBE_VERTICAL_URL}" &
  vertical_pid=$!
  trap 'kill "${vertical_pid}" 2>/dev/null || true' EXIT INT TERM
fi

tee_targets=$(IFS='|'; printf '%s' "${outputs[*]}")
exec "${INSTALL_DIR}/bin/ffmpeg" -hide_banner -nostdin -i "${input}" \
  -map 0:v? -map 0:a? -c copy -f tee "${tee_targets}"
