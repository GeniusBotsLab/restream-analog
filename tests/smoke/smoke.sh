#!/usr/bin/env bash
set -Eeuo pipefail

MEDIAMTX_BIN=${MEDIAMTX_BIN:?MEDIAMTX_BIN must point to the mediamtx binary}
FFMPEG_BIN=${FFMPEG_BIN:-ffmpeg}
FFPROBE_BIN=${FFPROBE_BIN:-ffprobe}
WORK=${WORK:-"$(mktemp -d "${TMPDIR:-/tmp}/restream-router-smoke.XXXXXX")"}
PAUSE_SECS=${PAUSE_SECS:-20}
# Измерено — переход в live на выходе через 5.6–6.7 с (2 опроса API + старт feeder + энкодер), в заставку через 3.4 с.
SWITCH_TOLERANCE_SECS=${SWITCH_TOLERANCE_SECS:-12}

ROUTER_PID=
PUBLISHER_PID=
FAKE_A_PID=
FAKE_B_PID=
FAKE_C_PID=
MONITOR_A_PID=
MONITOR_C_PID=
LISTENER_PID=
FAKE_A_WAS_ALIVE=0
FAKE_C_WAS_ALIVE=0
FAIL=0
TEST_STARTED=0

mkdir -p "$WORK"
export WORK

log() {
    printf '[smoke] %s\n' "$*" >&2
}

mark_fail() {
    log "FAIL: $*"
    FAIL=1
}

stop_pid() {
    local pid=${1:-}
    local attempt

    [[ -n "$pid" ]] || return 0

    if kill -0 "$pid" 2>/dev/null; then
        kill -TERM "$pid" 2>/dev/null || true

        for ((attempt = 0; attempt < 100; attempt++)); do
            if ! kill -0 "$pid" 2>/dev/null; then
                break
            fi
            sleep 0.1
        done

        if kill -0 "$pid" 2>/dev/null; then
            kill -KILL "$pid" 2>/dev/null || true
        fi
    fi

    wait "$pid" 2>/dev/null || true
}

stop_listener() {
    stop_pid "${1:-}"
}

cleanup() {
    stop_pid "$MONITOR_A_PID"
    stop_pid "$MONITOR_C_PID"
    stop_publisher
    stop_pid "$ROUTER_PID"
    stop_listener "$FAKE_A_PID"
    stop_listener "$FAKE_B_PID"
    stop_listener "$FAKE_C_PID"
}
trap cleanup EXIT INT TERM

file_size() {
    local path=$1

    if [[ -f "$path" ]]; then
        wc -c <"$path" | tr -d ' '
    else
        printf '0'
    fi
}

monitor_stream() {
    local name=$1
    local path=$2
    local pid=$3
    local metrics="$WORK/${name}.metrics"

    : >"$metrics"
    while true; do
        local now size alive

        now=$(date +%s)
        size=$(file_size "$path")
        alive=1
        if ! kill -0 "$pid" 2>/dev/null; then
            alive=0
        fi
        printf '%s %s %s\n' "$now" "$size" "$alive" >>"$metrics"
        sleep 2
    done
}

wait_for_growth() {
    local path=$1
    local timeout=$2
    local started now size

    started=$(date +%s)
    while true; do
        size=$(file_size "$path")
        if [[ "$size" -gt 0 ]]; then
            return 0
        fi
        now=$(date +%s)
        if (( now - started >= timeout )); then
            return 1
        fi
        sleep 1
    done
}

wait_for_file_growth_since() {
    local path=$1
    local previous_size=$2
    local timeout=$3
    local started now size

    started=$(date +%s)
    while true; do
        size=$(file_size "$path")
        if [[ "$size" -gt "$previous_size" ]]; then
            return 0
        fi
        now=$(date +%s)
        if (( now - started >= timeout )); then
            return 1
        fi
        sleep 1
    done
}

status_is() {
    local expected=$1

    python3 - "$WORK/state/status.json" "$expected" <<'PY'
import json
import sys

path, expected = sys.argv[1:]
try:
    with open(path, encoding="utf-8") as handle:
        status = json.load(handle)
except (FileNotFoundError, json.JSONDecodeError):
    raise SystemExit(1)

raise SystemExit(0 if status.get("inputs", {}).get("smoke-in") == expected else 1)
PY
}

wait_for_status() {
    local expected=$1
    local timeout=$2
    local started now

    started=$(date +%s)
    while true; do
        if status_is "$expected"; then
            return 0
        fi
        now=$(date +%s)
        if (( now - started >= timeout )); then
            return 1
        fi
        sleep 1
    done
}

record_timeline() {
    local event=$1

    printf '%s %s\n' "$(date +%s)" "$event" >>"$WORK/timeline.txt"
}

start_publisher() {
    log "starting OBS emulator"
    "$FFMPEG_BIN" -nostdin -hide_banner -loglevel warning \
        -re \
        -f lavfi -i 'testsrc2=size=1280x720:rate=30' \
        -f lavfi -i 'sine=frequency=1000:sample_rate=48000' \
        -c:v libx264 -preset veryfast -g 60 -pix_fmt yuv420p \
        -c:a aac -b:a 96k \
        -f flv "rtmp://127.0.0.1:19350/in/smoke-in" \
        >"$WORK/publisher.log" 2>&1 &
    PUBLISHER_PID=$!
    record_timeline live_start
}

stop_publisher() {
    if [[ -n "$PUBLISHER_PID" ]]; then
        log "stopping OBS emulator"
        record_timeline live_end
        stop_pid "$PUBLISHER_PID"
    fi
    PUBLISHER_PID=
}

listener_alive() {
    local pid=$1

    kill -0 "$pid" 2>/dev/null
}

write_config() {
    MEDIAMTX_BIN="$MEDIAMTX_BIN" FFMPEG_BIN="$FFMPEG_BIN" python3 - <<'PY'
import json
import os

work = os.environ["WORK"]
config = {
    "paths": {
        "log_dir": f"{work}/logs",
        "state_dir": f"{work}/state",
    },
    "binaries": {
        "ffmpeg": os.environ["FFMPEG_BIN"],
        "mediamtx": os.environ["MEDIAMTX_BIN"],
    },
    "network": {
        "rtmp_bind": "127.0.0.1",
        "rtmp_port": 19350,
        "api_port": 19997,
        "srt_port": 18890,
    },
    "video": {
        "fps": 30,
        "bitrate": "1500k",
        "audio_bitrate": "96k",
    },
    "fallback": {
        "image": None,
        "color": "black",
    },
    "inputs": [{
        "id": "smoke-in",
        "profile": "horizontal",
        "allowlist": ["127.0.0.1/32"],
        "auth": None,
        "srt": False,
    }],
    "outputs": [
        {"id": "fake-a", "enabled": True, "url_env": "FAKE_A_URL"},
        {"id": "fake-b", "enabled": True, "url_env": "FAKE_B_URL"},
        {"id": "fake-c", "enabled": True, "url_env": "FAKE_C_URL"},
    ],
    "routes": [{
        "input": "smoke-in",
        "outputs": ["fake-a", "fake-b", "fake-c"],
    }],
}
with open(f"{work}/routes.json", "w", encoding="utf-8") as handle:
    json.dump(config, handle, indent=2)
    handle.write("\n")
PY

    cat >"$WORK/router.env" <<'EOF'
FAKE_A_URL=rtmp://127.0.0.1:19401/app/key
FAKE_B_URL=rtmp://127.0.0.1:19402/app/key
FAKE_C_URL=rtmp://127.0.0.1:19403/app/key
EOF
}

start_fake_listener() {
    local label=$1
    local port=$2
    local target=$3

    "$FFMPEG_BIN" -nostdin -hide_banner -loglevel warning -listen 1 \
        -f flv -i "rtmp://127.0.0.1:${port}/app/key" \
        -c copy -f flv "$target" \
        >"$WORK/${label}.listener.log" 2>&1 &
    LISTENER_PID=$!
    printf '%s\n' "$(date +%s)" >"$WORK/${label}.listener.started"
}

media_duration() {
    local path=$1
    local value

    value=$(
        "$FFPROBE_BIN" -v error \
            -show_entries format=duration \
            -of default=noprint_wrappers=1:nokey=1 \
            "$path" 2>/dev/null || true
    )
    value=${value%%$'\n'*}

    if [[ "$value" =~ ^[0-9]+([.][0-9]+)?$ ]]; then
        printf '%s\n' "$value"
    else
        printf '0\n'
    fi
}

run_blackdetect() {
    local label=$1
    local path="$WORK/${label}.flv"
    local output="$WORK/${label}.blackdetect.log"

    "$FFMPEG_BIN" -nostdin -hide_banner -v info \
        -i "$path" \
        -vf 'blackdetect=d=1:pix_th=0.1' \
        -an -f null - \
        >"$WORK/${label}.blackdetect.stdout.log" 2>"$output"
}

report_and_validate() {
    local ended duration_a duration_b duration_c total_elapsed

    ended=$(date +%s)
    total_elapsed=$((ended - TEST_STARTED))
    duration_a=$(media_duration "$WORK/fake-a.flv")
    duration_b=$(media_duration "$WORK/fake-b.flv")
    duration_c=$(media_duration "$WORK/fake-c.flv")

    python3 - \
        "$WORK/fake-a.metrics" "$WORK/fake-c.metrics" \
        "$WORK/fake-a.blackdetect.log" "$WORK/fake-c.blackdetect.log" \
        "$WORK/timeline.txt" \
        "$FAKE_A_WAS_ALIVE" "$FAKE_C_WAS_ALIVE" \
        "$duration_a" "$duration_b" "$duration_c" \
        "$total_elapsed" "$PAUSE_SECS" "$SWITCH_TOLERANCE_SECS" "$ended" <<'PY'
import re
import sys

(
    metrics_a,
    metrics_c,
    black_a,
    black_c,
    timeline_path,
    alive_a,
    alive_c,
    dur_a,
    dur_b,
    dur_c,
    elapsed,
    pause_secs,
    switch_tolerance,
    test_ended,
) = sys.argv[1:]


def as_float(value):
    try:
        return float(value)
    except ValueError:
        return 0.0


def analyse_metrics(path):
    rows = []
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                timestamp, size, alive = line.split()
                rows.append((int(timestamp), int(size), int(alive)))
    except (FileNotFoundError, ValueError):
        return 1, 9999

    breaks = sum(1 for _, _, alive in rows if not alive)
    started = False
    previous_size = 0
    last_growth = None
    max_gap = 0

    for timestamp, size, _ in rows:
        if size > 0 and not started:
            started = True
            last_growth = timestamp
        elif started and size > previous_size:
            max_gap = max(max_gap, timestamp - last_growth)
            last_growth = timestamp

        if started and last_growth is not None:
            max_gap = max(max_gap, timestamp - last_growth)

        previous_size = size

    return breaks, max_gap


def first_growth_timestamp(path):
    previous_size = 0
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                timestamp, size, _alive = line.split()
                timestamp = int(timestamp)
                size = int(size)
                if size > previous_size:
                    return timestamp
                previous_size = size
    except (FileNotFoundError, ValueError):
        pass
    return None


def read_timeline():
    events = []
    try:
        with open(timeline_path, encoding="utf-8") as handle:
            for line in handle:
                timestamp, event = line.split()
                events.append((int(timestamp), event))
    except (FileNotFoundError, ValueError):
        return []

    return events


def parse_black_segments(path):
    pattern = re.compile(
        r"black_start:([0-9]+(?:\.[0-9]+)?)\s+"
        r"black_end:([0-9]+(?:\.[0-9]+)?)\s+"
        r"black_duration:([0-9]+(?:\.[0-9]+)?)"
    )
    segments = []
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                match = pattern.search(line)
                if match:
                    start, end, _duration = (float(value) for value in match.groups())
                    if end >= start:
                        segments.append((start, end))
    except FileNotFoundError:
        pass
    return segments


def overlap(start_a, end_a, start_b, end_b):
    return max(0.0, min(end_a, end_b) - max(start_a, start_b))


def black_metrics(metrics_path, black_path):
    t0 = first_growth_timestamp(metrics_path)
    events = read_timeline()
    if t0 is None or not events:
        return 9999.0, 0.0, False

    live_intervals = []
    pause_intervals = []
    current_live_start = None
    current_pause_start = None

    for timestamp, event in events:
        relative = float(timestamp - t0)
        if event == "live_start":
            if current_live_start is not None:
                live_intervals.append((current_live_start, relative))
            if current_pause_start is not None:
                pause_intervals.append((current_pause_start, relative))
                current_pause_start = None
            current_live_start = relative
        elif event == "live_end" and current_live_start is not None:
            live_intervals.append((current_live_start, relative))
            current_live_start = None
            current_pause_start = relative

    if current_live_start is not None:
        live_intervals.append((current_live_start, float(int(test_ended) - t0)))

    if len(live_intervals) < 2 or not pause_intervals:
        return 9999.0, 0.0, False

    segments = parse_black_segments(black_path)
    live_black = 0.0
    live_end_tolerance = 3.0

    for live_start, live_end in live_intervals:
        core_start = live_start + float(switch_tolerance)
        core_end = live_end - live_end_tolerance
        if core_end <= core_start:
            continue
        for black_start, black_end in segments:
            live_black += overlap(black_start, black_end, core_start, core_end)

    pause_black = 0.0
    for pause_start, pause_end in pause_intervals:
        for black_start, black_end in segments:
            pause_black += overlap(black_start, black_end, pause_start, pause_end)

    return live_black, pause_black, True


duration_a = as_float(dur_a)
duration_b = as_float(dur_b)
duration_c = as_float(dur_c)
elapsed = int(elapsed)
pause_secs = int(pause_secs)

breaks_a, gap_a = analyse_metrics(metrics_a)
breaks_c, gap_c = analyse_metrics(metrics_c)
live_black_a, pause_black_a, timeline_ok_a = black_metrics(metrics_a, black_a)
live_black_c, pause_black_c, timeline_ok_c = black_metrics(metrics_c, black_c)
alive_a_bool = alive_a == "1"
alive_c_bool = alive_c == "1"

print("")
print(
    "stream  duration_s  listener_breaks  max_no_growth_s  "
    "live_black_s  pause_black_s"
)
print(
    f"fake-a  {duration_a:10.1f}  {breaks_a:15d}  {gap_a:15d}  "
    f"{live_black_a:12.1f}  {pause_black_a:13.1f}"
)
print(
    f"fake-b  {duration_b:10.1f}  {'planned':>15}  {'n/a':>15}  "
    f"{'n/a':>12}  {'n/a':>13}"
)
print(
    f"fake-c  {duration_c:10.1f}  {breaks_c:15d}  {gap_c:15d}  "
    f"{live_black_c:12.1f}  {pause_black_c:13.1f}"
)
print(f"total elapsed: {elapsed}s")

minimum_duration = max(0, elapsed - 15)
minimum_pause_black = max(0, pause_secs - 8)
failed = (
    not alive_a_bool
    or not alive_c_bool
    or breaks_a != 0
    or breaks_c != 0
    or gap_a > 6
    or gap_c > 6
    or duration_a < minimum_duration
    or duration_c < minimum_duration
    or not timeline_ok_a
    or not timeline_ok_c
    or live_black_a > 2.0
    or live_black_c > 2.0
    or pause_black_a < minimum_pause_black
    or pause_black_c < minimum_pause_black
)
raise SystemExit(1 if failed else 0)
PY
}

main() {
    local local_size_before_live
    local live_switches

    write_config

    log "work directory: $WORK"
    start_fake_listener fake-a 19401 "$WORK/fake-a.flv"
    FAKE_A_PID=$LISTENER_PID
    start_fake_listener fake-b 19402 "$WORK/fake-b.flv"
    FAKE_B_PID=$LISTENER_PID
    start_fake_listener fake-c 19403 "$WORK/fake-c.flv"
    FAKE_C_PID=$LISTENER_PID

    sleep 1

    log "starting router"
    python3 -m restream_router run \
        --config "$WORK/routes.json" \
        --env-file "$WORK/router.env" \
        >"$WORK/router.log" 2>&1 &
    ROUTER_PID=$!

    sleep 3
    start_publisher

    if ! wait_for_growth "$WORK/fake-a.flv" 40; then
        mark_fail "fake-a did not start growing within 40 seconds"
    fi
    if ! wait_for_growth "$WORK/fake-b.flv" 40; then
        mark_fail "fake-b did not start growing within 40 seconds"
    fi
    if ! wait_for_growth "$WORK/fake-c.flv" 40; then
        mark_fail "fake-c did not start growing within 40 seconds"
    fi

    TEST_STARTED=$(date +%s)
    monitor_stream fake-a "$WORK/fake-a.flv" "$FAKE_A_PID" &
    MONITOR_A_PID=$!
    monitor_stream fake-c "$WORK/fake-c.flv" "$FAKE_C_PID" &
    MONITOR_C_PID=$!

    log "keeping live source for 20 seconds"
    sleep 20

    stop_publisher
    log "waiting ${PAUSE_SECS}s for fallback"
    if ! wait_for_status fallback "$PAUSE_SECS"; then
        mark_fail "status.json did not report fallback during publisher pause"
    fi
    sleep "$PAUSE_SECS"

    local_size_before_live=$(file_size "$WORK/fake-a.flv")
    start_publisher

    if ! wait_for_status live 15; then
        mark_fail "status.json did not return to live within 15 seconds after publisher restart"
    fi

    if ! wait_for_file_growth_since "$WORK/fake-a.flv" "$local_size_before_live" 15; then
        mark_fail "fake-a did not continue receiving video after publisher returned"
    fi

    sleep 20

    log "intentionally killing fake-b listener"
    stop_listener "$FAKE_B_PID"
    printf '%s\n' "$(date +%s)" >"$WORK/fake-b.listener.exited"
    FAKE_B_PID=

    sleep 15

    if listener_alive "$FAKE_A_PID"; then
        FAKE_A_WAS_ALIVE=1
    else
        mark_fail "fake-a listener ended before test completion"
    fi

    if listener_alive "$FAKE_C_PID"; then
        FAKE_C_WAS_ALIVE=1
    else
        mark_fail "fake-c listener ended before test completion"
    fi

    if ! grep -Eqi 'error|fail|refus|disconnect|reconnect|broken pipe|connection reset' \
        "$WORK/logs/output--smoke-in--fake-b.log" 2>/dev/null; then
        mark_fail "fake-b output log contains no reconnect/error evidence"
    fi

    live_switches=$(grep -Fic 'switched to live' "$WORK/logs/supervisor.log" 2>/dev/null || true)
    if (( live_switches < 2 )); then
        mark_fail "supervisor.log contains ${live_switches} 'switched to live' messages; expected at least 2"
    fi

    stop_pid "$MONITOR_A_PID"
    MONITOR_A_PID=
    stop_pid "$MONITOR_C_PID"
    MONITOR_C_PID=

    stop_publisher

    log "stopping fake-a/fake-c listeners before ffprobe and blackdetect"
    stop_listener "$FAKE_A_PID"
    FAKE_A_PID=
    stop_listener "$FAKE_C_PID"
    FAKE_C_PID=

    if ! run_blackdetect fake-a; then
        mark_fail "blackdetect failed for fake-a"
    fi
    if ! run_blackdetect fake-c; then
        mark_fail "blackdetect failed for fake-c"
    fi

    if ! report_and_validate; then
        mark_fail "continuity, duration, or live/fallback video criteria failed"
    fi

    if (( FAIL != 0 )); then
        log "smoke test failed; artifacts kept in $WORK"
        return 1
    fi

    log "PASS; artifacts kept in $WORK"
}

main "$@"
