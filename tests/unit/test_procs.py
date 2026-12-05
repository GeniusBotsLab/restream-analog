from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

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

    def poll(self) -> int | None:
        return self.returncode

    def wait(self, timeout: float | None = None) -> int | None:
        self.wait_calls.append(timeout)
        if not self._wait_results:
            return self.returncode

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


@pytest.mark.parametrize(
    "scheme",
    ["rtsp", "rtsps", "rtmp", "rtmps", "srt", "https"],
)
def test_redact_line_masks_stream_url_userinfo_and_query_credentials(
    scheme: str,
) -> None:
    line = (
        f"input {scheme}://user:${{PASS_VALUE}}@example.invalid/live"
        "?pass=${PASS_VALUE}&key=${STREAM_KEY}&token=${TOKEN_VALUE}"
        "&passphrase=${PASSPHRASE_VALUE}&streamid=${STREAM_ID}\n"
    )

    result = procs.redact_line(line)

    assert result == "input <stream-url>\n"
    assert "${PASS_VALUE}" not in result
    assert "${STREAM_KEY}" not in result
    assert "${TOKEN_VALUE}" not in result
    assert "${PASSPHRASE_VALUE}" not in result
    assert "${STREAM_ID}" not in result


def test_redact_line_keeps_loopback_url_but_masks_query_credentials() -> None:
    line = (
        "input rtmp://127.0.0.1/live?pass=${PASS_VALUE}"
        "&key=${STREAM_KEY}&token=${TOKEN_VALUE}"
        "&passphrase=${PASSPHRASE_VALUE}&streamid=${STREAM_ID}\n"
    )

    result = procs.redact_line(line)

    assert "rtmp://127.0.0.1/live" in result
    assert "<stream-url>" not in result
    assert "pass=***" in result
    assert "key=***" in result
    assert "token=***" in result
    assert "passphrase=***" in result
    assert "streamid=***" in result
    assert "${PASS_VALUE}" not in result
    assert "${STREAM_KEY}" not in result
    assert "${TOKEN_VALUE}" not in result
    assert "${PASSPHRASE_VALUE}" not in result
    assert "${STREAM_ID}" not in result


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


@pytest.mark.skipif(os.name != "nt", reason="Windows named-pipe implementation")
def test_create_windows_overlapped_pipe_only_marks_parent_client_overlapped(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _WinApiCall:
        def __init__(self, result: object) -> None:
            self.result = result
            self.calls: list[tuple[object, ...]] = []
            self.restype: object | None = None
            self.argtypes: object | None = None

        def __call__(self, *args: object) -> object:
            self.calls.append(args)
            return self.result

    create_named_pipe = _WinApiCall(101)
    create_file = _WinApiCall(102)
    set_handle_information = _WinApiCall(1)
    close_handle = _WinApiCall(1)
    kernel32 = SimpleNamespace(
        CreateNamedPipeW=create_named_pipe,
        CreateFileW=create_file,
        SetHandleInformation=set_handle_information,
        CloseHandle=close_handle,
    )
    opened_streams: list[_Stream] = []

    def fake_fdopen(fd: int, mode: str, buffering: int) -> _Stream:
        assert fd in {1101, 1102}
        assert mode in {"rb", "wb"}
        assert buffering == 0
        stream = _Stream()
        opened_streams.append(stream)
        return stream

    monkeypatch.setattr(
        procs.ctypes,
        "windll",
        SimpleNamespace(kernel32=kernel32),
    )
    monkeypatch.setattr(procs.msvcrt, "open_osfhandle", lambda handle, flags: handle + 1000)
    monkeypatch.setattr(procs.os, "fdopen", fake_fdopen)

    parent_end, child_end = procs._create_windows_overlapped_pipe(child_reads=True)

    assert create_named_pipe.calls[0][1] == procs._PIPE_ACCESS_INBOUND
    assert create_named_pipe.calls[0][1] & procs._FILE_FLAG_OVERLAPPED == 0
    assert create_file.calls[0][1] == procs._GENERIC_WRITE
    assert create_file.calls[0][5] == procs._FILE_FLAG_OVERLAPPED
    assert set_handle_information.calls == [
        (101, procs._HANDLE_FLAG_INHERIT, procs._HANDLE_FLAG_INHERIT),
        (102, procs._HANDLE_FLAG_INHERIT, 0),
    ]
    assert close_handle.calls == []
    assert parent_end is opened_streams[1]
    assert child_end is opened_streams[0]


@pytest.mark.skipif(os.name != "nt", reason="Windows named-pipe integration test")
def test_spawn_windows_child_stdio_is_synchronous_and_parent_is_overlapped(
    tmp_path: Path,
) -> None:
    import ctypes
    import msvcrt
    from ctypes import wintypes

    ERROR_IO_PENDING = 997
    WAIT_OBJECT_0 = 0
    INFINITE = 0xFFFFFFFF

    class OVERLAPPED(ctypes.Structure):
        _fields_ = [
            ("Internal", ctypes.c_size_t),
            ("InternalHigh", ctypes.c_size_t),
            ("Offset", wintypes.DWORD),
            ("OffsetHigh", wintypes.DWORD),
            ("hEvent", wintypes.HANDLE),
        ]

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateEventW.argtypes = [
        wintypes.LPVOID,
        wintypes.BOOL,
        wintypes.BOOL,
        wintypes.LPCWSTR,
    ]
    kernel32.CreateEventW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.GetOverlappedResult.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(OVERLAPPED),
        ctypes.POINTER(wintypes.DWORD),
        wintypes.BOOL,
    ]
    kernel32.ReadFile.argtypes = [
        wintypes.HANDLE,
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(OVERLAPPED),
    ]
    kernel32.WriteFile.argtypes = [
        wintypes.HANDLE,
        wintypes.LPCVOID,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(OVERLAPPED),
    ]
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]

    def complete_overlapped(
        operation: object,
        handle: int,
        buffer: object,
        size: int,
    ) -> int:
        event = kernel32.CreateEventW(None, True, False, None)
        assert event

        overlapped = OVERLAPPED()
        overlapped.hEvent = event
        transferred = wintypes.DWORD()

        try:
            success = operation(
                wintypes.HANDLE(handle),
                buffer,
                size,
                ctypes.byref(transferred),
                ctypes.byref(overlapped),
            )
            if not success:
                assert ctypes.get_last_error() == ERROR_IO_PENDING
                assert kernel32.WaitForSingleObject(event, INFINITE) == WAIT_OBJECT_0
                assert kernel32.GetOverlappedResult(
                    wintypes.HANDLE(handle),
                    ctypes.byref(overlapped),
                    ctypes.byref(transferred),
                    False,
                )
            return transferred.value
        finally:
            kernel32.CloseHandle(event)

    payload = b"pipe-ok"
    child_code = (
        "import sys; "
        f"data = sys.stdin.buffer.read({len(payload)}); "
        "sys.stdout.buffer.write(data); "
        "sys.stdout.buffer.flush()"
    )
    proc = procs.spawn(
        [sys.executable, "-c", child_code],
        tmp_path / "child.log",
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )

    try:
        assert proc.stdin is not None
        assert proc.stdout is not None

        write_buffer = ctypes.create_string_buffer(payload)
        stdin_handle = msvcrt.get_osfhandle(proc.stdin.fileno())
        assert complete_overlapped(
            kernel32.WriteFile,
            stdin_handle,
            write_buffer,
            len(payload),
        ) == len(payload)

        proc.stdin.close()

        read_buffer = ctypes.create_string_buffer(len(payload))
        stdout_handle = msvcrt.get_osfhandle(proc.stdout.fileno())
        assert complete_overlapped(
            kernel32.ReadFile,
            stdout_handle,
            read_buffer,
            len(payload),
        ) == len(payload)
        assert read_buffer.raw == payload
        assert proc.wait(timeout=5) == 0
    finally:
        if proc.poll() is None:
            procs.terminate(proc, timeout=1)
        else:
            if proc.stdin is not None:
                proc.stdin.close()
            if proc.stdout is not None:
                proc.stdout.close()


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


def test_spawn_windows_uses_overlapped_parent_pipe_ends(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    captured: dict[str, object] = {}
    process = _SpawnProcessStub()
    parent_stdin = _Stream()
    child_stdin = _Stream()
    parent_stdout = _Stream()
    child_stdout = _Stream()
    pipe_requests: list[bool] = []

    def fake_popen(argv: list[str], **kwargs: object) -> _SpawnProcessStub:
        captured["argv"] = argv
        captured.update(kwargs)
        return process

    def fake_create_pipe(*, child_reads: bool) -> tuple[_Stream, _Stream]:
        pipe_requests.append(child_reads)
        if child_reads:
            return parent_stdin, child_stdin
        return parent_stdout, child_stdout

    monkeypatch.setattr(procs, "IS_WINDOWS", True)
    monkeypatch.setattr(procs.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(procs, "_create_windows_overlapped_pipe", fake_create_pipe)
    monkeypatch.setattr(procs, "_assign_windows_job", lambda proc: None)

    result = procs.spawn(
        ["command"],
        tmp_path / "child.log",
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )

    assert result is process
    assert pipe_requests == [True, False]
    assert captured["stdin"] is child_stdin
    assert captured["stdout"] is child_stdout
    assert captured["stdin"] is not subprocess.PIPE
    assert captured["stdout"] is not subprocess.PIPE
    assert process.stdin is parent_stdin
    assert process.stdout is parent_stdout
    assert child_stdin.closed
    assert child_stdout.closed
    assert not parent_stdin.closed
    assert not parent_stdout.closed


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
    assert proc.kill_calls == 1
    assert taskkill_calls == []
    assert proc.wait_calls == [0.25, None]
    assert proc.stdin.closed
    assert proc.stdout.closed


def test_terminate_windows_terminates_job_after_parent_exits_immediately(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = _FakeProcess([17])
    proc._restream_job_handle = object()
    job_calls: list[_FakeProcess] = []
    taskkill_calls: list[int] = []

    monkeypatch.setattr(procs, "IS_WINDOWS", True)
    monkeypatch.setattr(
        procs,
        "_terminate_windows_job",
        lambda process: job_calls.append(process) or True,
    )
    monkeypatch.setattr(
        procs,
        "_taskkill_tree",
        lambda pid: taskkill_calls.append(pid) or True,
    )
    monkeypatch.setattr(procs, "_close_windows_job", lambda process: None)

    assert procs.terminate(proc, timeout=0.25) == 17
    assert proc.terminate_calls == 1
    assert proc.kill_calls == 0
    assert job_calls == [proc]
    assert taskkill_calls == []
    assert proc.wait_calls == [0.25, None]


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
    assert proc.kill_calls == 1
    assert taskkill_calls == [12345]
    assert proc.wait_calls == [0.25, None]


def test_terminate_windows_uses_taskkill_after_fast_parent_exit_without_job(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proc = _FakeProcess([19])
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
        monkeypatch.setattr(procs, "_terminate_windows_job", lambda process: False)
        monkeypatch.setattr(procs, "_taskkill_tree", lambda pid: True)
        monkeypatch.setattr(procs, "_close_windows_job", lambda process: None)
    else:

        def missing_killpg(_pid: int, _sig: signal.Signals) -> None:
            raise ProcessLookupError

        monkeypatch.setattr(procs.os, "killpg", missing_killpg)

    assert procs.terminate(proc) == 31
    assert proc.stdin.closed
    assert proc.stdout.closed
