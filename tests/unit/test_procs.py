from __future__ import annotations

import signal
import subprocess
from pathlib import Path

import pytest

from restream_router import procs


class _Stream:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


class _FakeProcess:
    def __init__(self, wait_results: list[object], pid: int = 12345) -> None:
        self.pid = pid
        self.stdin = _Stream()
        self.stdout = _Stream()
        self.returncode: int | None = None
        self._wait_results = list(wait_results)
        self.wait_calls: list[float | None] = []
        self.terminate_calls = 0
        self.kill_calls = 0

    def wait(self, timeout: float | None = None) -> int | None:
        self.wait_calls.append(timeout)
        result = self._wait_results.pop(0)
        if isinstance(result, BaseException):
            raise result
        self.returncode = result if isinstance(result, int) else None
        return self.returncode

    def terminate(self) -> None:
        self.terminate_calls += 1

    def kill(self) -> None:
        self.kill_calls += 1


class _SpawnProcessStub:
    def __init__(self, pid: int = 12345) -> None:
        self.pid = pid
        self.stdin = None
        self.stdout = None
        self.stderr = None
        self.returncode: int | None = None

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int | None:
        del timeout
        return self.returncode


def test_redact_line_masks_stream_url_query_credentials_and_explicit_values() -> None:
    line = (
        "output rtmp://example.invalid/live/${STREAM_KEY} "
        "pass=${PASS_VALUE} token=${TOKEN_VALUE} "
        "credential=${EXPLICIT_VALUE}\n"
    )

    result = procs.redact_line(line, ["${EXPLICIT_VALUE}"])

    assert "<stream-url>" in result
    assert "rtmp://example.invalid" not in result
    assert "pass=***" in result
    assert "token=***" in result
    assert "${PASS_VALUE}" not in result
    assert "${TOKEN_VALUE}" not in result
    assert "${EXPLICIT_VALUE}" not in result


def test_spawn_windows_uses_creationflags_and_assigns_job(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    captured: dict[str, object] = {}
    process = _SpawnProcessStub()
    job = object()

    def fake_popen(argv: list[str], **kwargs: object) -> _SpawnProcessStub:
        captured["argv"] = argv
        captured.update(kwargs)
        return process

    monkeypatch.setattr(procs, "IS_WINDOWS", True)
    monkeypatch.setattr(procs.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(procs, "_assign_windows_job", lambda proc: job)

    result = procs.spawn(["command", "--flag"], tmp_path / "logs" / "child.log")

    assert result is process
    assert captured["argv"] == ["command", "--flag"]
    assert captured["creationflags"] == 0x08000000 | 0x00000200
    assert captured["stderr"] is subprocess.PIPE
    assert "start_new_session" not in captured
    assert process._restream_job_handle is job


def test_spawn_posix_uses_start_new_session_without_creationflags(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    captured: dict[str, object] = {}
    process = object()

    def fake_popen(argv: list[str], **kwargs: object) -> object:
        captured["argv"] = argv
        captured.update(kwargs)
        return process

    monkeypatch.setattr(procs, "IS_WINDOWS", False)
    monkeypatch.setattr(procs.subprocess, "Popen", fake_popen)

    result = procs.spawn(["command"], tmp_path / "child.log")

    assert result is process
    assert captured["argv"] == ["command"]
    assert captured["start_new_session"] is True
    assert captured["stderr"] is subprocess.PIPE
    assert "creationflags" not in captured


def test_terminate_windows_uses_job_for_hard_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = _FakeProcess(
        [
            subprocess.TimeoutExpired(["command"], 0.25),
            17,
        ]
    )
    proc._restream_job_handle = object()
    taskkill_calls: list[int] = []

    monkeypatch.setattr(procs, "IS_WINDOWS", True)
    monkeypatch.setattr(procs, "_terminate_windows_job", lambda process: True)
    monkeypatch.setattr(
        procs,
        "_taskkill_tree",
        lambda pid: taskkill_calls.append(pid) or True,
    )
    monkeypatch.setattr(procs, "_close_windows_job", lambda process: None)

    assert procs.terminate(proc, timeout=0.25) == 17
    assert proc.terminate_calls == 1
    assert proc.kill_calls == 0
    assert taskkill_calls == []
    assert proc.wait_calls == [0.25, None]
    assert proc.stdin.closed
    assert proc.stdout.closed


def test_terminate_windows_falls_back_to_taskkill_tree(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = _FakeProcess(
        [
            subprocess.TimeoutExpired(["command"], 0.25),
            19,
        ]
    )
    taskkill_calls: list[int] = []

    monkeypatch.setattr(procs, "IS_WINDOWS", True)
    monkeypatch.setattr(procs, "_terminate_windows_job", lambda process: False)
    monkeypatch.setattr(
        procs,
        "_taskkill_tree",
        lambda pid: taskkill_calls.append(pid) or True,
    )
    monkeypatch.setattr(procs, "_close_windows_job", lambda process: None)

    assert procs.terminate(proc, timeout=0.25) == 19
    assert proc.terminate_calls == 1
    assert proc.kill_calls == 0
    assert taskkill_calls == [12345]
    assert proc.wait_calls == [0.25, None]


def test_terminate_posix_signals_process_group_then_kills_after_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = _FakeProcess(
        [
            subprocess.TimeoutExpired(["command"], 0.5),
            23,
        ],
        pid=456,
    )
    killpg_calls: list[tuple[int, signal.Signals]] = []

    def fake_killpg(pid: int, sig: signal.Signals) -> None:
        killpg_calls.append((pid, sig))

    monkeypatch.setattr(procs, "IS_WINDOWS", False)
    monkeypatch.setattr(procs.os, "killpg", fake_killpg)

    assert procs.terminate(proc, timeout=0.5) == 23
    assert killpg_calls == [
        (456, signal.SIGTERM),
        (456, signal.SIGKILL),
    ]
    assert proc.terminate_calls == 0
    assert proc.kill_calls == 0
    assert proc.wait_calls == [0.5, None]
    assert proc.stdin.closed
    assert proc.stdout.closed


@pytest.mark.parametrize("is_windows", [False, True])
def test_terminate_swallows_process_lookup_error(
    monkeypatch: pytest.MonkeyPatch, is_windows: bool
) -> None:
    proc = _FakeProcess([31])

    monkeypatch.setattr(procs, "IS_WINDOWS", is_windows)

    if is_windows:

        def missing_terminate() -> None:
            raise ProcessLookupError

        proc.terminate = missing_terminate  # type: ignore[method-assign]
        monkeypatch.setattr(procs, "_close_windows_job", lambda process: None)
    else:

        def missing_killpg(_pid: int, _sig: signal.Signals) -> None:
            raise ProcessLookupError

        monkeypatch.setattr(procs.os, "killpg", missing_killpg)

    assert procs.terminate(proc) == 31
    assert proc.stdin.closed
    assert proc.stdout.closed
