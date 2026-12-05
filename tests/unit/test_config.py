import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from restream_router.config import RouterConfig, validate_config, warnings

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLE_CONFIG = REPO_ROOT / "config" / "routes.example.json"


def run_cli(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    process_env = os.environ.copy()
    if env is not None:
        process_env.update(env)
    return subprocess.run(
        [sys.executable, "-m", "restream_router", *args],
        cwd=REPO_ROOT,
        env=process_env,
        text=True,
        capture_output=True,
        check=False,
    )


def write_config(tmp_path: Path, config: dict) -> Path:
    path = tmp_path / "routes.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


def load_example_config(tmp_path: Path) -> dict:
    config = json.loads(EXAMPLE_CONFIG.read_text(encoding="utf-8"))
    config["paths"] = {
        "log_dir": str(tmp_path / "logs"),
        "state_dir": str(tmp_path / "state"),
    }
    config.setdefault(
        "network",
        {
            "rtmp_bind": "127.0.0.1",
            "rtmp_port": 19350,
            "api_port": 19997,
            "srt_port": 18890,
        },
    )
    return config


def test_check_config_accepts_example_config() -> None:
    result = run_cli("check-config", "--config", str(EXAMPLE_CONFIG))

    assert result.returncode == 0, result.stderr or result.stdout


@pytest.mark.parametrize(
    ("mutate", "description"),
    [
        (
            lambda config: config["inputs"].append(
                {
                    **config["inputs"][0],
                    "id": config["inputs"][0]["id"],
                }
            ),
            "duplicate input id",
        ),
        (
            lambda config: config["routes"].append(
                {"input": "missing-input", "outputs": ["vk"]}
            ),
            "route with unknown input",
        ),
        (
            lambda config: config["routes"].append(
                {"input": "obs-main", "outputs": ["missing-output"]}
            ),
            "route with unknown output",
        ),
        (
            lambda config: config["inputs"][0].update({"profile": "diagonal"}),
            "invalid profile",
        ),
    ],
)
def test_check_config_rejects_invalid_configs(
    tmp_path: Path,
    mutate,
    description: str,
) -> None:
    config = load_example_config(tmp_path)
    mutate(config)
    config_path = write_config(tmp_path, config)

    result = run_cli("check-config", "--config", str(config_path))

    assert result.returncode != 0, f"{description} unexpectedly passed: {result.stdout}"


def test_print_plan_works_without_secrets(tmp_path: Path) -> None:
    config_path = write_config(tmp_path, load_example_config(tmp_path))
    env = {
        "VK_URL": "",
        "YOUTUBE_URL": "",
        "YOUTUBE_VERTICAL_URL": "",
        "VK_VERTICAL_URL": "",
        "TWITCH_URL": "",
        "KICK_URL": "",
        "RTMP_PUBLISH_USER": "",
        "RTMP_PUBLISH_PASS": "",
    }

    result = run_cli("print-plan", "--config", str(config_path), env=env)

    assert result.returncode == 0, result.stderr or result.stdout


def test_print_plan_never_prints_env_file_secret(tmp_path: Path) -> None:
    config = load_example_config(tmp_path)
    config_path = write_config(tmp_path, config)
    env_file = tmp_path / "router.env"
    env_file.write_text(
        """# test-only values
VK_URL=rtmp://x/app/${VK_STREAM_KEY}
YOUTUBE_URL=rtmp://x/app/${YOUTUBE_STREAM_KEY}
""",
        encoding="utf-8",
    )

    result = run_cli(
        "print-plan",
        "--config",
        str(config_path),
        "--env-file",
        str(env_file),
    )

    assert result.returncode == 0, result.stderr or result.stdout
    assert "${VK_STREAM_KEY}" not in result.stdout
    assert "${VK_STREAM_KEY}" not in result.stderr


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (
            lambda config: config["inputs"][0].pop("allowlist"),
            "allowlist",
        ),
        (
            lambda config: config["inputs"][0].update({"allowlist": ["not-a-cidr"]}),
            "invalid allowlist CIDR",
        ),
    ],
)
def test_check_config_rejects_missing_or_invalid_allowlist(
    tmp_path: Path,
    mutate,
    expected: str,
) -> None:
    config = load_example_config(tmp_path)
    mutate(config)
    config_path = write_config(tmp_path, config)

    result = run_cli("check-config", "--config", str(config_path))

    assert result.returncode != 0
    assert expected in (result.stderr + result.stdout)


@pytest.mark.parametrize("bitrate", ["abc", "100M"])
def test_check_config_rejects_invalid_video_bitrate(tmp_path: Path, bitrate: str) -> None:
    config = load_example_config(tmp_path)
    config.setdefault("video", {})["bitrate"] = bitrate
    config_path = write_config(tmp_path, config)

    result = run_cli("check-config", "--config", str(config_path))

    assert result.returncode != 0
    assert "video.bitrate" in (result.stderr + result.stdout)


def test_open_allowlist_is_valid_but_warns(tmp_path: Path) -> None:
    config = load_example_config(tmp_path)
    config["inputs"][0]["allowlist"] = ["0.0.0.0/0"]
    config_path = write_config(tmp_path, config)

    result = run_cli("check-config", "--config", str(config_path))

    assert result.returncode == 0, result.stderr or result.stdout

    validated = validate_config(config)
    router_config = RouterConfig(raw=validated, env={}, config_path=str(config_path))
    assert any("allows all addresses" in warning for warning in warnings(router_config))


def test_panel_and_limits_defaults_are_applied(tmp_path: Path) -> None:
    config = load_example_config(tmp_path)
    config.pop("panel", None)
    config.pop("limits", None)

    validated = validate_config(config)

    assert validated["panel"] == {"enabled": True, "port": 8787}
    assert validated["limits"] == {"warn_processes": 64}


def test_one_hundred_outputs_are_valid_and_warn_about_process_count(tmp_path: Path) -> None:
    config = load_example_config(tmp_path)
    input_id = config["inputs"][0]["id"]
    outputs = [
        {
            "id": f"output-{number:03d}",
            "url_env": f"OUTPUT_{number:03d}_URL",
        }
        for number in range(100)
    ]
    config["outputs"] = outputs
    config["routes"] = [
        {
            "input": input_id,
            "outputs": [output["id"] for output in outputs],
        }
    ]

    validated = validate_config(config)
    router_config = RouterConfig(
        raw=validated,
        env={},
        config_path=str(tmp_path / "routes.json"),
    )
    config_warnings = warnings(router_config)
    expected_processes = 1 + 2 * len(config["inputs"]) + len(outputs)

    assert len(validated["outputs"]) == 100
    assert any(
        f"about {expected_processes} processes" in warning
        for warning in config_warnings
    )
    assert any("limits.warn_processes=64" in warning for warning in config_warnings)
