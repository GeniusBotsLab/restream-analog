from __future__ import annotations

import json
from pathlib import Path

from restream_router.config import load_config
from restream_router.supervisor import RouterSupervisor


class FakeProcess:
    next_pid = 1000

    def __init__(self, *_args, stdin=None, stdout=None, **_kwargs):
        self.pid = FakeProcess.next_pid
        FakeProcess.next_pid += 1
        self.returncode = None
        self.stdin = stdin
        self.stdout = stdout

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        del timeout
        if self.returncode is None:
            self.returncode = 0
        return self.returncode


def _write_config(path: Path, state_dir: Path, log_dir: Path, outputs: list[dict]) -> None:
    path.write_text(
        json.dumps(
            {
                "paths": {"state_dir": str(state_dir), "log_dir": str(log_dir)},
                "binaries": {"ffmpeg": "ffmpeg", "mediamtx": "mediamtx"},
                "network": {"rtmp_port": 1935, "api_port": 9997, "srt_port": 8890},
                "panel": {"enabled": False, "port": 8787},
                "inputs": [{
                    "id": "cam",
                    "profile": "horizontal",
                    "allowlist": ["127.0.0.1/32"],
                }],
                "outputs": outputs,
                "routes": [{"input": "cam", "outputs": [item["id"] for item in outputs]}],
            }
        ),
        encoding="utf-8",
    )


def test_control_stop_start_restart_and_reload(monkeypatch, tmp_path):
    config_path = tmp_path / "router.json"
    state_dir = tmp_path / "state"
    log_dir = tmp_path / "log"

    _write_config(
        config_path,
        state_dir,
        log_dir,
        [{"id": "youtube", "url_env": "OUT_URL"}],
    )
    monkeypatch.setenv("OUT_URL", "rtmp://example.invalid/live/secret")

    spawned = []
    terminated = []

    def fake_spawn(argv, log_path, **kwargs):
        del argv, log_path
        process = FakeProcess(**kwargs)
        spawned.append(process)
        return process

    def fake_terminate(process, timeout=5.0):
        del timeout
        process.returncode = 0
        terminated.append(process.pid)
        return 0

    monkeypatch.setattr("restream_router.supervisor.procs.spawn", fake_spawn)
    monkeypatch.setattr("restream_router.supervisor.procs.terminate", fake_terminate)

    config = load_config(str(config_path), None)
    supervisor = RouterSupervisor(config)

    def fake_path_data(name):
        if name == "in/cam":
            return {"online": True, "tracks": [{"type": "video"}], "bytesReceived": 100}
        if name == "out/cam":
            return {"online": True, "bytesReceived": 100, "bytesSent": 100}
        return None

    monkeypatch.setattr(supervisor, "_path_data", fake_path_data)
    monkeypatch.setattr(supervisor, "_ensure_relay", lambda ident: supervisor.relays.setdefault(ident, _Relay()))

    supervisor._render_mediamtx()
    supervisor._tick()
    supervisor._tick()

    output_name = "output:cam:youtube"
    assert supervisor._alive(output_name)

    ok, _message = supervisor.control("stop", output_name)
    assert ok
    supervisor._tick()
    assert output_name in supervisor.manual_stopped
    assert not supervisor._alive(output_name)

    supervisor._tick()
    assert not supervisor._alive(output_name)

    ok, _message = supervisor.control("start", output_name)
    assert ok
    supervisor._tick()
    assert supervisor._alive(output_name)

    before_restart = len(terminated)
    ok, _message = supervisor.control("restart", "all")
    assert ok
    supervisor._tick()
    assert len(terminated) > before_restart

    _write_config(
        config_path,
        state_dir,
        log_dir,
        [
            {"id": "youtube", "url_env": "OUT_URL"},
            {"id": "backup", "url_env": "OUT_URL"},
        ],
    )
    ok, _message = supervisor.control("reload", "all")
    assert ok
    supervisor._tick()

    snapshot = supervisor.status_snapshot()
    names = {item["name"] for item in snapshot["output_details"]}
    assert "output:cam:backup" in names

    serialized = json.dumps(snapshot)
    assert "rtmp://example.invalid/live/secret" not in serialized
    assert "<stream-url>" in serialized


class _Relay:
    def set_source(self, _source):
        pass

    def set_destination(self, _destination):
        pass

    def stop(self):
        pass
