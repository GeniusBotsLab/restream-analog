from pathlib import Path

import pytest

from restream_router.commands import (
    feeder_fallback_argv,
    feeder_live_argv,
    masked_argv,
    output_argv,
    parse_progress,
    program_argv,
    progress_path,
)
from restream_router.config import RouterConfig, validate_config


@pytest.fixture
def config(tmp_path: Path) -> RouterConfig:
    raw = {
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
        "inputs": [
            {
                "id": "camera-main",
                "profile": "horizontal",
                "allowlist": ["127.0.0.1/32"],
            }
        ],
        "outputs": [
            {
                "id": "external-main",
                "url_env": "EXTERNAL_STREAM_URL",
            }
        ],
        "routes": [
            {
                "input": "camera-main",
                "outputs": ["external-main"],
            }
        ],
    }
    return RouterConfig(
        raw=validate_config(raw),
        env={},
        config_path=str(tmp_path / "routes.json"),
    )


@pytest.mark.parametrize(
    ("builder", "name"),
    [
        (
            lambda config: feeder_live_argv(config, "camera-main"),
            "feeder:camera-main",
        ),
        (
            lambda config: feeder_fallback_argv(config, "camera-main", "horizontal"),
            "fallback:camera-main",
        ),
        (
            lambda config: program_argv(config, "camera-main", "horizontal"),
            "program:camera-main",
        ),
        (
            lambda config: output_argv(
                config,
                "camera-main",
                config.outputs[0],
                "rtmps://publisher.example.invalid/live/${EXTERNAL_STREAM_URL}",
            ),
            "output:camera-main:external-main",
        ),
    ],
)
def test_all_ffmpeg_argv_builders_include_progress_and_stats_period(
    config: RouterConfig,
    builder,
    name: str,
) -> None:
    argv = builder(config)
    expected_progress_path = str(progress_path(config, name))

    progress_index = argv.index("-progress")
    stats_period_index = argv.index("-stats_period")

    assert argv[progress_index + 1] == expected_progress_path
    assert argv[stats_period_index + 1] == "2"


def test_masked_argv_hides_external_stream_url(config: RouterConfig) -> None:
    external_url = "rtmps://publisher.example.invalid/live/${EXTERNAL_STREAM_URL}"
    argv = output_argv(config, "camera-main", config.outputs[0], external_url)

    masked = masked_argv(argv)

    assert external_url not in masked
    assert "<stream-url>" in masked
    assert "rtmp://127.0.0.1:19350/out/camera-main" in masked


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("rtmp://127.0.0.1.evil.com/app/x", "<stream-url>"),
        ("rtmp://evil.com/127.0.0.1/key", "<stream-url>"),
        ("rtmp://127.0.0.1:1935/in/a", "rtmp://127.0.0.1:1935/in/a"),
        ("srt://localhost:9000?mode=listener", "srt://localhost:9000?mode=listener"),
        ("udp://[::1]:1234", "udp://[::1]:1234"),
        ("pipe:1", "pipe:1"),
        ("/var/lib/restream/input.ts", "/var/lib/restream/input.ts"),
    ],
)
def test_masked_argv_only_keeps_exact_local_stream_hosts(
    value: str,
    expected: str,
) -> None:
    assert masked_argv([value]) == [expected]


def test_parse_progress_uses_the_last_ffmpeg_progress_block() -> None:
    sample = """frame=30
fps=15.0
bitrate=1000.0kbits/s
out_time_us=1000000
progress=continue
frame=120
fps=29.97
bitrate=2450.5kbits/s
out_time_us=4500000
progress=end
"""

    parsed = parse_progress(sample)

    assert parsed == {
        "fps": 29.97,
        "kbps": 2450.5,
        "out_time_s": 4.5,
    }
