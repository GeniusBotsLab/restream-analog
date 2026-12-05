import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["python3", "-m", "restream_router", *args],
        cwd=REPO_ROOT,
        env=os.environ.copy(),
        text=True,
        capture_output=True,
        check=False,
    )


def render_config(tmp_path: Path, inputs: list[dict[str, Any]]) -> Any:
    yaml = pytest.importorskip("yaml")

    config = {
        "paths": {
            "log_dir": str(tmp_path / "logs"),
            "state_dir": str(tmp_path / "state"),
        },
        "binaries": {
            "ffmpeg": "ffmpeg",
            "mediamtx": "mediamtx",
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
        "inputs": inputs,
        "outputs": [
            {
                "id": "out",
                "enabled": True,
                "url_env": "OUT_URL",
            }
        ],
        "routes": [
            {
                "input": item["id"],
                "outputs": ["out"],
            }
            for item in inputs
        ],
    }
    config_path = tmp_path / "routes.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")

    result = run_cli("render-mediamtx", "--config", str(config_path))

    assert result.returncode == 0, result.stderr or result.stdout
    rendered = yaml.safe_load(result.stdout)
    assert isinstance(rendered, dict)
    return rendered


def walk_values(value: Any):
    if isinstance(value, dict):
        for child in value.values():
            yield from walk_values(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk_values(child)
    else:
        yield value


def values_for_key(value: Any, expected_key: str) -> list[Any]:
    found: list[Any] = []
    if isinstance(value, dict):
        for key, child in value.items():
            if key == expected_key:
                found.append(child)
            found.extend(values_for_key(child, expected_key))
    elif isinstance(value, list):
        for child in value:
            found.extend(values_for_key(child, expected_key))
    return found


def test_render_mediamtx_is_valid_yaml_and_contains_allowlists(tmp_path: Path) -> None:
    rendered = render_config(
        tmp_path,
        [
            {
                "id": "plain",
                "profile": "horizontal",
                "allowlist": ["192.0.2.10/32"],
                "auth": None,
                "srt": False,
            },
            {
                "id": "protected",
                "profile": "vertical",
                "allowlist": ["198.51.100.0/24"],
                "auth": {
                    "user_env": "PUBLISH_USER",
                    "pass_env": "PUBLISH_PASS",
                },
                "srt": True,
            },
        ],
    )

    auth_users = values_for_key(rendered, "authInternalUsers")
    assert auth_users, "rendered MediaMTX YAML must define authInternalUsers"

    all_values = {str(value) for value in walk_values(auth_users)}
    assert "192.0.2.10/32" in all_values
    assert "198.51.100.0/24" in all_values


def test_render_mediamtx_api_permission_is_only_for_localhost_user(tmp_path: Path) -> None:
    rendered = render_config(
        tmp_path,
        [
            {
                "id": "plain",
                "profile": "horizontal",
                "allowlist": ["127.0.0.1/32"],
                "auth": None,
                "srt": False,
            },
            {
                "id": "protected",
                "profile": "vertical",
                "allowlist": ["198.51.100.0/24"],
                "auth": {
                    "user_env": "PUBLISH_USER",
                    "pass_env": "PUBLISH_PASS",
                },
                "srt": False,
            },
        ],
    )

    auth_users = rendered["authInternalUsers"]
    api_users = [
        user
        for user in auth_users
        if any(permission.get("action") == "api" for permission in user["permissions"])
    ]

    assert len(api_users) == 1
    assert api_users[0]["user"] == "any"
    assert api_users[0]["ips"] == ["127.0.0.1", "::1"]


def test_render_mediamtx_disables_srt_when_no_input_allows_it(tmp_path: Path) -> None:
    rendered = render_config(
        tmp_path,
        [
            {
                "id": "only-rtmp",
                "profile": "horizontal",
                "allowlist": ["127.0.0.1/32"],
                "auth": None,
                "srt": False,
            }
        ],
    )

    srt_values = values_for_key(rendered, "srt")
    assert srt_values, "rendered MediaMTX YAML must explicitly configure SRT"
    assert all(value is False for value in srt_values)


def test_render_mediamtx_enables_srt_when_an_input_allows_it(tmp_path: Path) -> None:
    rendered = render_config(
        tmp_path,
        [
            {
                "id": "rtmp-only",
                "profile": "horizontal",
                "allowlist": ["127.0.0.1/32"],
                "auth": None,
                "srt": False,
            },
            {
                "id": "srt-enabled",
                "profile": "vertical",
                "allowlist": ["127.0.0.1/32"],
                "auth": None,
                "srt": True,
            },
        ],
    )

    srt_values = values_for_key(rendered, "srt")
    assert srt_values, "rendered MediaMTX YAML must explicitly configure SRT"
    assert any(value is True for value in srt_values)
