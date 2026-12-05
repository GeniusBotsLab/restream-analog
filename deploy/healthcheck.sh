#!/usr/bin/env bash
set -Eeuo pipefail

STATUS_FILE=/var/lib/restream-analog/status.json
MAX_AGE_SECONDS=30

python3 - "$STATUS_FILE" "$MAX_AGE_SECONDS" <<'PY'
import datetime as dt
import json
import sys
import time

status_path = sys.argv[1]
max_age = int(sys.argv[2])

try:
    with open(status_path, encoding="utf-8") as handle:
        status = json.load(handle)
except (OSError, json.JSONDecodeError) as error:
    print(f"healthcheck: status.json недоступен: {error}", file=sys.stderr)
    raise SystemExit(1)

updated_at = status.get("updated_at")
try:
    if isinstance(updated_at, (int, float)):
        updated_timestamp = float(updated_at)
    elif isinstance(updated_at, str):
        updated_timestamp = dt.datetime.fromisoformat(
            updated_at.replace("Z", "+00:00")
        ).timestamp()
    else:
        raise ValueError("updated_at отсутствует")
except (TypeError, ValueError) as error:
    print(f"healthcheck: некорректный updated_at: {error}", file=sys.stderr)
    raise SystemExit(1)

age = time.time() - updated_timestamp
if age > max_age or age < -max_age:
    print(f"healthcheck: status устарел, возраст {age:.1f} с", file=sys.stderr)
    raise SystemExit(1)

inputs = status.get("inputs", {})
if not isinstance(inputs, dict):
    print("healthcheck: inputs имеет неверный формат", file=sys.stderr)
    raise SystemExit(1)

processes = status.get("processes", {})
if not isinstance(processes, dict) or not any(
    name.startswith("program:") for name in processes
):
    print("healthcheck: отсутствует процесс program:*", file=sys.stderr)
    raise SystemExit(1)

modes = []
for input_id, mode in sorted(inputs.items()):
    if mode not in ("live", "fallback"):
        print(
            f"healthcheck: неизвестный режим входа {input_id}: {mode}",
            file=sys.stderr,
        )
        raise SystemExit(1)
    modes.append(f"{input_id}={mode}")

print(f"healthcheck: ok; age={age:.1f}s; inputs: {', '.join(modes) or 'none'}")
PY
