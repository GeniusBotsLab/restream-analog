#!/usr/bin/env bash
set -Eeuo pipefail

ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$ROOT"

overall_status=0

have() {
    command -v "$1" >/dev/null 2>&1
}

run_check() {
    local name=$1
    shift

    if "$@"; then
        printf '[lint] %s: OK\n' "$name"
    else
        printf '[lint] %s: FAILED\n' "$name" >&2
        overall_status=1
    fi
}

run_shell_checks() {
    local status=0
    local -a shell_files=()

    while IFS= read -r -d '' file; do
        shell_files+=("$file")
    done < <(find . \
        -path './agent-board' -prune -o \
        -type f \( -name '*.sh' -o -path './deploy/bin/*' \) \
        -print0)

    if ((${#shell_files[@]} == 0)); then
        return 0
    fi

    bash -n "${shell_files[@]}" || status=1

    if have shellcheck; then
        shellcheck "${shell_files[@]}" || status=1
    else
        printf '[lint] shellcheck not installed; skipping\n' >&2
    fi

    return "$status"
}

run_python_compile_checks() {
    find restream_router -type f -name '*.py' -exec python3 -m py_compile {} +
}

run_json_checks() {
    local file
    local status=0

    while IFS= read -r -d '' file; do
        python3 -m json.tool "$file" >/dev/null || status=1
    done < <(find . \
        -path './.git' -prune -o \
        -path './agent-board' -prune -o \
        -type f -name '*.json' -print0)

    return "$status"
}

run_yaml_checks() {
    local -a yaml_files=()

    if ! python3 -c 'import yaml' >/dev/null 2>&1; then
        printf '[lint] PyYAML not installed; skipping YAML parsing\n' >&2
        return 0
    fi

    while IFS= read -r -d '' file; do
        yaml_files+=("$file")
    done < <(find . \
        -path './.git' -prune -o \
        -path './agent-board' -prune -o \
        -type f \( -name '*.yml' -o -name '*.yaml' \) -print0)

    if ((${#yaml_files[@]} == 0)); then
        return 0
    fi

    python3 - "${yaml_files[@]}" <<'PY'
import sys

import yaml

for filename in sys.argv[1:]:
    with open(filename, encoding="utf-8") as handle:
        list(yaml.safe_load_all(handle))
PY
}

run_systemd_checks() {
    local -a services=()
    local filtered
    local output
    local runtime_dir=
    local service
    local status=0

    if ! have systemd-analyze; then
        printf '[lint] systemd-analyze not installed; skipping unit verification\n' >&2
        return 0
    fi

    while IFS= read -r -d '' service; do
        services+=("$service")
    done < <(find deploy/systemd -type f -name '*.service' -print0 2>/dev/null || true)

    if ((EUID != 0)); then
        runtime_dir=$(mktemp -d) || return 1
    fi

    for service in "${services[@]}"; do
        if [[ -n "$runtime_dir" ]]; then
            output=$(XDG_RUNTIME_DIR="$runtime_dir" systemd-analyze --man=no --user verify "$service" 2>&1 || true)
        else
            output=$(systemd-analyze --man=no verify "$service" 2>&1 || true)
        fi

        filtered=$(printf '%s\n' "$output" |
            grep -vE 'Command .* is not executable: No such file or directory' || true)

        if [[ -n "$filtered" ]]; then
            printf '%s\n' "$filtered" >&2
            status=1
        fi
    done

    if [[ -n "$runtime_dir" ]]; then
        rm -rf "$runtime_dir"
    fi

    return "$status"
}

run_ruff_checks() {
    if have ruff; then
        ruff check restream_router tests
    else
        printf '[lint] ruff not installed; skipping ruff check\n' >&2
    fi
}

run_check 'shell syntax and shellcheck' run_shell_checks
run_check 'Python compilation' run_python_compile_checks
run_check 'JSON parsing' run_json_checks
run_check 'YAML parsing' run_yaml_checks
run_check 'systemd unit verification' run_systemd_checks
run_check 'ruff' run_ruff_checks

if ((overall_status != 0)); then
    printf '[lint] one or more checks failed\n' >&2
    exit 1
fi

printf '[lint] all checks passed\n'
