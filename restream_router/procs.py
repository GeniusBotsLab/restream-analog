from __future__ import annotations

import ipaddress
import os
import re
import signal
import subprocess
import threading
from pathlib import Path
from typing import BinaryIO

IS_WINDOWS = os.name == "nt"

_CREATE_NO_WINDOW = 0x08000000
_CREATE_NEW_PROCESS_GROUP = 0x00000200

_URL_RE = re.compile(r"(?i)(?:rtmps?|srt|https?)://[^\s\"'<>]+")
_QUERY_SECRET_RE = re.compile(
    r"(?i)\b(pass|key|token|passphrase|streamid)=([^&\s]+)"
)

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_longlong),
            ("PerJobUserTimeLimit", ctypes.c_longlong),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_ulonglong),
            ("WriteOperationCount", ctypes.c_ulonglong),
            ("OtherOperationCount", ctypes.c_ulonglong),
            ("ReadTransferCount", ctypes.c_ulonglong),
            ("WriteTransferCount", ctypes.c_ulonglong),
            ("OtherTransferCount", ctypes.c_ulonglong),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]


def _is_loopback_host(host: str | None) -> bool:
    if not host:
        return False

    normalized = host.rstrip(".").lower()
    if normalized == "localhost":
        return True

    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def _redact_url_match(match: re.Match[str]) -> str:
    url = match.group(0)
    authority = url.split("://", 1)[1].split("/", 1)[0].rsplit("@", 1)[-1]
    host = authority

    if host.startswith("["):
        host = host[1:].split("]", 1)[0]
    elif ":" in host:
        host = host.rsplit(":", 1)[0]

    if _is_loopback_host(host):
        return url
    return "<stream-url>"


def redact_line(line: str, secrets: list[str] | None = None) -> str:
    """Mask stream URLs, common query credentials, and explicitly supplied secrets."""
    result = line

    for secret in secrets or []:
        if secret and len(secret) >= 4:
            result = result.replace(secret, "***")

    result = _URL_RE.sub(_redact_url_match, result)
    return _QUERY_SECRET_RE.sub(lambda match: f"{match.group(1)}=***", result)


def _open_log_file(log_path: Path) -> BinaryIO:
    if IS_WINDOWS:
        return log_path.open("ab")

    fd = os.open(
        log_path,
        os.O_WRONLY | os.O_CREAT | os.O_APPEND,
        0o600,
    )
    return os.fdopen(fd, "ab")


def _drain_stderr(
    stream: BinaryIO,
    log_file: BinaryIO,
    secrets: list[str],
) -> None:
    try:
        for raw_line in iter(stream.readline, b""):
            line = raw_line.decode("utf-8", errors="replace")
            log_file.write(redact_line(line, secrets).encode("utf-8", errors="replace"))
            log_file.flush()
    finally:
        _close_stream(stream)
        _close_stream(log_file)


def _assign_windows_job(proc: subprocess.Popen) -> object | None:
    """Assign *proc* to a kill-on-close Job Object, returning its handle."""
    if not IS_WINDOWS:
        return None

    try:
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        kernel32.SetInformationJobObject.argtypes = [
            wintypes.HANDLE,
            wintypes.INT,
            wintypes.LPVOID,
            wintypes.DWORD,
        ]
        kernel32.AssignProcessToJobObject.argtypes = [
            wintypes.HANDLE,
            wintypes.HANDLE,
        ]

        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            raise ctypes.WinError()

        limits = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        limits.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE

        if not kernel32.SetInformationJobObject(
            job,
            _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(limits),
            ctypes.sizeof(limits),
        ):
            kernel32.CloseHandle(job)
            raise ctypes.WinError()

        process_handle = getattr(proc, "_handle", None)
        if process_handle is None or not kernel32.AssignProcessToJobObject(
            job,
            wintypes.HANDLE(process_handle),
        ):
            kernel32.CloseHandle(job)
            raise ctypes.WinError()

        return job
    except (AttributeError, OSError):
        return None


def _terminate_windows_job(proc: subprocess.Popen) -> bool:
    job = getattr(proc, "_restream_job_handle", None)
    if not job or not IS_WINDOWS:
        return False

    try:
        return bool(ctypes.windll.kernel32.TerminateJobObject(job, 1))
    except (AttributeError, OSError):
        return False


def _close_windows_job(proc: subprocess.Popen) -> None:
    job = getattr(proc, "_restream_job_handle", None)
    if not job or not IS_WINDOWS:
        return

    try:
        ctypes.windll.kernel32.CloseHandle(job)
    except (AttributeError, OSError):
        pass
    finally:
        try:
            delattr(proc, "_restream_job_handle")
        except AttributeError:
            pass


def _taskkill_tree(pid: int) -> bool:
    try:
        result = subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(pid)],
            check=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def spawn(
    argv: list[str],
    log_path: Path,
    *,
    stdin: BinaryIO | int | None = None,
    stdout: BinaryIO | int | None = None,
    redact: list[str] | None = None,
) -> subprocess.Popen:
    """Start a child process and asynchronously write redacted stderr to *log_path*."""
    log_path.parent.mkdir(parents=True, exist_ok=True)

    kwargs: dict[str, object] = {
        "stdin": stdin,
        "stdout": stdout,
        "stderr": subprocess.PIPE,
    }

    if IS_WINDOWS:
        kwargs["creationflags"] = _CREATE_NO_WINDOW | _CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True

    proc = subprocess.Popen(argv, **kwargs)

    if IS_WINDOWS:
        job = _assign_windows_job(proc)
        if job is not None:
            proc._restream_job_handle = job

    stderr_stream = getattr(proc, "stderr", None)
    if stderr_stream is not None:
        log_file = _open_log_file(log_path)
        thread = threading.Thread(
            target=_drain_stderr,
            args=(stderr_stream, log_file, list(redact or [])),
            name="restream-router-stderr",
            daemon=True,
        )
        thread.start()
        proc._restream_stderr_thread = thread

    return proc


def _close_stream(stream: object | None) -> None:
    if stream is None:
        return
    try:
        close = getattr(stream, "close", None)
        if close is not None:
            close()
    except (OSError, ValueError):
        pass


def terminate(proc: subprocess.Popen, timeout: float = 5.0) -> int | None:
    """
    Terminate a process and, on POSIX, its complete process group.

    Pipe ends owned by the parent are closed even if signalling or waiting fails.
    """
    try:
        try:
            if IS_WINDOWS:
                proc.terminate()
            else:
                os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, OSError):
            pass

        try:
            return proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                if IS_WINDOWS:
                    if not _terminate_windows_job(proc) and not _taskkill_tree(proc.pid):
                        proc.kill()
                else:
                    os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, OSError):
                pass

            try:
                return proc.wait()
            except (ProcessLookupError, OSError):
                return getattr(proc, "returncode", None)
        except (ProcessLookupError, OSError):
            return getattr(proc, "returncode", None)
    finally:
        if IS_WINDOWS:
            _close_windows_job(proc)
        _close_stream(getattr(proc, "stdin", None))
        _close_stream(getattr(proc, "stdout", None))
