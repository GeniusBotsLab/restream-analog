from __future__ import annotations

import ipaddress
import os
import re
import signal
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import BinaryIO

IS_WINDOWS = os.name == "nt"

_CREATE_NO_WINDOW = 0x08000000
_CREATE_NEW_PROCESS_GROUP = 0x00000200

_URL_RE = re.compile(r"(?i)(?:rtmps?|rtsps?|srt|https?)://[^\s\"'<>]+")
_QUERY_SECRET_RE = re.compile(
    r"(?i)\b(pass|key|token|passphrase|streamid)=([^&\s]+)"
)

if IS_WINDOWS:
    import ctypes
    import msvcrt
    from ctypes import wintypes

    _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000

    _FILE_FLAG_OVERLAPPED = 0x40000000
    _PIPE_ACCESS_INBOUND = 0x00000001
    _PIPE_ACCESS_OUTBOUND = 0x00000002
    _PIPE_TYPE_BYTE = 0x00000000
    _PIPE_READMODE_BYTE = 0x00000000
    _PIPE_WAIT = 0x00000000
    _PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
    _GENERIC_READ = 0x80000000
    _GENERIC_WRITE = 0x40000000
    _OPEN_EXISTING = 3
    _HANDLE_FLAG_INHERIT = 0x00000001
    _INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value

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


_LOG_ROTATE_BYTES = 8 * 1024 * 1024


def _open_log_file(log_path: Path) -> BinaryIO:
    try:
        if log_path.is_file() and log_path.stat().st_size >= _LOG_ROTATE_BYTES:
            rotated = log_path.with_name(log_path.name + ".1")
            if rotated.exists():
                rotated.unlink()
            log_path.replace(rotated)
    except OSError:
        pass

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
            if line.strip():
                line = f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {line}"
            log_file.write(redact_line(line, secrets).encode("utf-8", errors="replace"))
            log_file.flush()
    finally:
        _close_stream(stream)
        _close_stream(log_file)


def _create_windows_overlapped_pipe(
    *,
    child_reads: bool,
) -> tuple[BinaryIO, BinaryIO]:
    """
    Create a named-pipe pair as ``(parent_end, child_end)``.

    The child/server end is a synchronous inheritable handle suitable for a
    child's CRT stdin/stdout. The parent/client end is non-inheritable and
    overlapped for relay I/O and cancellation.
    """
    if not IS_WINDOWS:
        raise RuntimeError("Windows overlapped pipes are unavailable on this platform")

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateNamedPipeW.restype = wintypes.HANDLE
    kernel32.CreateNamedPipeW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
    ]
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    kernel32.SetHandleInformation.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
    ]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    pipe_name = rf"\\.\pipe\restream-router-{uuid.uuid4().hex}"
    server_access = _PIPE_ACCESS_INBOUND if child_reads else _PIPE_ACCESS_OUTBOUND
    client_access = _GENERIC_WRITE if child_reads else _GENERIC_READ
    child_mode = "rb" if child_reads else "wb"
    parent_mode = "wb" if child_reads else "rb"

    server_handle: int | None = None
    client_handle: int | None = None
    child_stream: BinaryIO | None = None
    parent_stream: BinaryIO | None = None

    try:
        server_handle = kernel32.CreateNamedPipeW(
            pipe_name,
            server_access,
            _PIPE_TYPE_BYTE
            | _PIPE_READMODE_BYTE
            | _PIPE_WAIT
            | _PIPE_REJECT_REMOTE_CLIENTS,
            1,
            65536,
            65536,
            0,
            None,
        )
        if server_handle == _INVALID_HANDLE_VALUE:
            raise ctypes.WinError()

        client_handle = kernel32.CreateFileW(
            pipe_name,
            client_access,
            0,
            None,
            _OPEN_EXISTING,
            _FILE_FLAG_OVERLAPPED,
            None,
        )
        if client_handle == _INVALID_HANDLE_VALUE:
            raise ctypes.WinError()

        if not kernel32.SetHandleInformation(
            server_handle,
            _HANDLE_FLAG_INHERIT,
            _HANDLE_FLAG_INHERIT,
        ):
            raise ctypes.WinError()

        if not kernel32.SetHandleInformation(
            client_handle,
            _HANDLE_FLAG_INHERIT,
            0,
        ):
            raise ctypes.WinError()

        child_fd = msvcrt.open_osfhandle(server_handle, os.O_BINARY)
        server_handle = None
        child_stream = os.fdopen(child_fd, child_mode, buffering=0)

        parent_fd = msvcrt.open_osfhandle(client_handle, os.O_BINARY)
        client_handle = None
        parent_stream = os.fdopen(parent_fd, parent_mode, buffering=0)

        return parent_stream, child_stream
    except BaseException:
        _close_stream(parent_stream)
        _close_stream(child_stream)

        if client_handle is not None:
            kernel32.CloseHandle(client_handle)
        if server_handle is not None:
            kernel32.CloseHandle(server_handle)
        raise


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
    env: dict[str, str] | None = None,
) -> subprocess.Popen:
    """Start a child process and asynchronously write redacted stderr to *log_path*."""
    log_path.parent.mkdir(parents=True, exist_ok=True)

    parent_stdin: BinaryIO | None = None
    parent_stdout: BinaryIO | None = None
    child_stdin: BinaryIO | None = None
    child_stdout: BinaryIO | None = None

    try:
        popen_stdin = stdin
        popen_stdout = stdout

        if IS_WINDOWS and stdin is subprocess.PIPE:
            parent_stdin, child_stdin = _create_windows_overlapped_pipe(
                child_reads=True,
            )
            popen_stdin = child_stdin

        if IS_WINDOWS and stdout is subprocess.PIPE:
            parent_stdout, child_stdout = _create_windows_overlapped_pipe(
                child_reads=False,
            )
            popen_stdout = child_stdout

        kwargs: dict[str, object] = {
            "stdin": popen_stdin,
            "stdout": popen_stdout,
            "stderr": subprocess.PIPE,
        }
        if env is not None:
            kwargs["env"] = env

        if IS_WINDOWS:
            kwargs["creationflags"] = _CREATE_NO_WINDOW | _CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True

        proc = subprocess.Popen(argv, **kwargs)
    except BaseException:
        _close_stream(child_stdin)
        _close_stream(child_stdout)
        _close_stream(parent_stdin)
        _close_stream(parent_stdout)
        raise

    _close_stream(child_stdin)
    _close_stream(child_stdout)

    if parent_stdin is not None:
        proc.stdin = parent_stdin
    if parent_stdout is not None:
        proc.stdout = parent_stdout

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
        if IS_WINDOWS:
            try:
                proc.terminate()
            except (ProcessLookupError, OSError):
                pass

            try:
                proc.wait(timeout=timeout)
            except (subprocess.TimeoutExpired, ProcessLookupError, OSError):
                pass

            if not _terminate_windows_job(proc):
                _taskkill_tree(proc.pid)

            try:
                if proc.poll() is None:
                    proc.kill()
            except (ProcessLookupError, OSError):
                pass

            try:
                return proc.wait()
            except (ProcessLookupError, OSError):
                return getattr(proc, "returncode", None)

        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except (ProcessLookupError, OSError):
            pass

        try:
            return proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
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
