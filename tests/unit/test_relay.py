from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
import uuid

import pytest

from restream_router import procs
from restream_router.relay import (
    TS_PACKET,
    TS_SYNC_BYTE,
    PipeRelay,
    _windows_overlapped_write,
    align_ts,
)


def _packet(fill: int) -> bytes:
    return bytes((TS_SYNC_BYTE,)) + bytes((fill,)) * (TS_PACKET - 1)


def _read_exact(fd: int, size: int, timeout: float = 3.0) -> bytes:
    result: queue.Queue[bytes | BaseException] = queue.Queue()

    def reader() -> None:
        try:
            chunks = bytearray()
            while len(chunks) < size:
                chunk = os.read(fd, size - len(chunks))
                if not chunk:
                    raise EOFError(
                        f"pipe closed after {len(chunks)} bytes; expected {size}"
                    )
                chunks.extend(chunk)
            result.put(bytes(chunks))
        except BaseException as exc:
            result.put(exc)

    threading.Thread(target=reader, daemon=True).start()
    received = result.get(timeout=timeout)
    if isinstance(received, BaseException):
        raise received
    return received


def _fill_pipe(fd: int) -> None:
    os.set_blocking(fd, False)
    try:
        while True:
            os.write(fd, b"x" * 65536)
    except BlockingIOError:
        pass
    finally:
        os.set_blocking(fd, True)


def _create_windows_overlapped_destination() -> tuple[object, int]:
    """
    Create a byte-mode named-pipe destination whose write end is overlapped.

    The returned file object owns the server/write HANDLE. The returned fd owns
    the client/read HANDLE and must be closed by the caller.
    """
    import ctypes
    import msvcrt
    from ctypes import wintypes

    FILE_FLAG_OVERLAPPED = 0x40000000
    GENERIC_READ = 0x80000000
    OPEN_EXISTING = 3
    PIPE_ACCESS_OUTBOUND = 0x00000002
    PIPE_READMODE_BYTE = 0x00000000
    PIPE_TYPE_BYTE = 0x00000000
    PIPE_WAIT = 0x00000000
    ERROR_PIPE_CONNECTED = 535
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateNamedPipeW.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
    )
    kernel32.CreateNamedPipeW.restype = wintypes.HANDLE
    kernel32.CreateFileW.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    )
    kernel32.CreateFileW.restype = wintypes.HANDLE
    kernel32.ConnectNamedPipe.argtypes = (wintypes.HANDLE, ctypes.c_void_p)
    kernel32.ConnectNamedPipe.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL

    name = rf"\\.\pipe\restream-router-relay-{uuid.uuid4().hex}"
    server = kernel32.CreateNamedPipeW(
        name,
        PIPE_ACCESS_OUTBOUND | FILE_FLAG_OVERLAPPED,
        PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT,
        1,
        4096,
        4096,
        0,
        None,
    )
    if server == INVALID_HANDLE_VALUE:
        raise ctypes.WinError(ctypes.get_last_error())

    client = kernel32.CreateFileW(
        name,
        GENERIC_READ,
        0,
        None,
        OPEN_EXISTING,
        0,
        None,
    )
    if client == INVALID_HANDLE_VALUE:
        error = ctypes.get_last_error()
        kernel32.CloseHandle(server)
        raise ctypes.WinError(error)

    if not kernel32.ConnectNamedPipe(server, None):
        error = ctypes.get_last_error()
        if error != ERROR_PIPE_CONNECTED:
            kernel32.CloseHandle(client)
            kernel32.CloseHandle(server)
            raise ctypes.WinError(error)

    try:
        server_fd = msvcrt.open_osfhandle(server, os.O_BINARY)
    except BaseException:
        kernel32.CloseHandle(client)
        kernel32.CloseHandle(server)
        raise

    return os.fdopen(server_fd, "wb", buffering=0), msvcrt.open_osfhandle(
        client, os.O_BINARY
    )


class _StalledDestination:
    def __init__(self) -> None:
        self._closed = threading.Event()
        self.write_started = threading.Event()
        self.closed = False

    def write(self, _data: bytes) -> int:
        self.write_started.set()
        self._closed.wait()
        raise BrokenPipeError("destination closed")

    def flush(self) -> None:
        return None

    def close(self) -> None:
        self.closed = True
        self._closed.set()


class _CancellationOnlyDestination:
    """A blocked write which deliberately ignores close() from another thread."""

    def __init__(self) -> None:
        self._cancelled = threading.Event()
        self.write_started = threading.Event()
        self.closed = False
        self.cancelled = False

    def write(self, _data: bytes) -> int:
        self.write_started.set()
        self._cancelled.wait()
        raise BrokenPipeError("destination I/O cancelled")

    def flush(self) -> None:
        return None

    def cancel_io(self) -> None:
        self.cancelled = True
        self._cancelled.set()

    def close(self) -> None:
        self.closed = True


def _writer_threads(relay: PipeRelay) -> list[threading.Thread]:
    prefix = f"{relay._name}-writer"
    return [
        thread
        for thread in threading.enumerate()
        if thread.name.startswith(prefix) and thread.is_alive()
    ]


def _relay_threads(relay: PipeRelay) -> list[threading.Thread]:
    prefix = f"{relay._name}-"
    return [
        thread
        for thread in threading.enumerate()
        if thread.name.startswith(prefix) and thread.is_alive()
    ]


def _wait_for_no_writer(relay: PipeRelay, timeout: float = 1.0) -> None:
    deadline = time.monotonic() + timeout
    while _writer_threads(relay) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not _writer_threads(relay)


def _wait_for_no_relay_threads(relay: PipeRelay, timeout: float = 2.0) -> None:
    deadline = time.monotonic() + timeout
    while _relay_threads(relay) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not _relay_threads(relay)


def test_align_ts_discards_garbage_before_confirmed_sync() -> None:
    packets = _packet(0x11) + _packet(0x22) + _packet(0x33)

    output, remainder, synced = align_ts(b"garbage-before-ts" + packets, False)

    assert output == packets
    assert remainder == b""
    assert synced is True


def test_align_ts_keeps_truncated_packet_until_completed() -> None:
    packets = _packet(0x11) + _packet(0x22) + _packet(0x33)
    first_part = packets[: TS_PACKET * 2 + 17]

    output, remainder, synced = align_ts(first_part, False)

    assert output == packets[: TS_PACKET * 2]
    assert remainder == first_part[TS_PACKET * 2 :]
    assert synced is True

    output, remainder, synced = align_ts(
        remainder + packets[TS_PACKET * 2 + 17 :],
        synced,
    )

    assert output == packets[TS_PACKET * 2 :]
    assert remainder == b""
    assert synced is True


def test_align_ts_rejects_false_sync_without_three_confirmations() -> None:
    packets = _packet(0x41) + _packet(0x42) + _packet(0x43)
    false_sync_candidate = bytes((TS_SYNC_BYTE,)) + b"x" * 399

    output, remainder, synced = align_ts(false_sync_candidate + packets, False)

    assert output == packets
    assert remainder == b""
    assert synced is True


def test_pipe_relay_relays_aligned_packets_over_os_pipe() -> None:
    source_read_fd, source_write_fd = os.pipe()
    destination_read_fd, destination_write_fd = os.pipe()
    source = os.fdopen(source_read_fd, "rb", buffering=0)
    source_writer = os.fdopen(source_write_fd, "wb", buffering=0)
    destination = os.fdopen(destination_write_fd, "wb", buffering=0)
    relay = PipeRelay(read_size=TS_PACKET * 4)
    packets = _packet(0x51) + _packet(0x52) + _packet(0x53)

    try:
        relay.set_destination(destination)
        relay.set_source(source)
        source_writer.write(b"noise" + packets)

        assert _read_exact(destination_read_fd, len(packets)) == packets
        assert relay.wait_bytes_relayed(len(packets), timeout=1.0)
        assert relay.bytes_relayed == len(packets)
    finally:
        relay.stop()
        source_writer.close()
        try:
            os.close(destination_read_fd)
        except OSError:
            pass


def test_pipe_relay_source_change_keeps_destination_open() -> None:
    source_one_read_fd, source_one_write_fd = os.pipe()
    source_two_read_fd, source_two_write_fd = os.pipe()
    destination_read_fd, destination_write_fd = os.pipe()

    source_one = os.fdopen(source_one_read_fd, "rb", buffering=0)
    source_one_writer = os.fdopen(source_one_write_fd, "wb", buffering=0)
    source_two = os.fdopen(source_two_read_fd, "rb", buffering=0)
    source_two_writer = os.fdopen(source_two_write_fd, "wb", buffering=0)
    destination = os.fdopen(destination_write_fd, "wb", buffering=0)
    relay = PipeRelay(read_size=TS_PACKET * 4)
    packets = _packet(0x61) + _packet(0x62) + _packet(0x63)

    try:
        relay.set_destination(destination)
        relay.set_source(source_one)
        relay.set_source(source_two)

        assert source_one.closed
        assert not destination.closed

        source_two_writer.write(packets)
        assert _read_exact(destination_read_fd, len(packets)) == packets
        assert not destination.closed
    finally:
        relay.stop()
        source_one_writer.close()
        source_two_writer.close()
        try:
            os.close(destination_read_fd)
        except OSError:
            pass


def test_pipe_relay_stop_does_not_hang_for_idle_source() -> None:
    source_read_fd, source_write_fd = os.pipe()
    source = os.fdopen(source_read_fd, "rb", buffering=0)
    source_writer = os.fdopen(source_write_fd, "wb", buffering=0)
    relay = PipeRelay()

    try:
        relay.set_source(source)

        started = time.monotonic()
        relay.stop(timeout=2.0)
        elapsed = time.monotonic() - started

        assert elapsed < 5.0
    finally:
        source_writer.close()
        relay.stop()


def test_threaded_relay_stop_respects_timeout_with_blocked_source() -> None:
    source_read_fd, source_write_fd = os.pipe()
    source = os.fdopen(source_read_fd, "rb", buffering=0)
    source_writer = os.fdopen(source_write_fd, "wb", buffering=0)
    relay = PipeRelay(force_threaded=True)

    try:
        relay.set_source(source)
        time.sleep(0.05)

        started = time.monotonic()
        relay.stop(timeout=0.1)
        elapsed = time.monotonic() - started

        assert elapsed <= 1.1
    finally:
        source_writer.close()
        relay.stop(timeout=0.1)


def test_threaded_relay_stop_respects_timeout_with_blocked_destination() -> None:
    source_read_fd, source_write_fd = os.pipe()
    destination_read_fd, destination_write_fd = os.pipe()
    source = os.fdopen(source_read_fd, "rb", buffering=0)
    source_writer = os.fdopen(source_write_fd, "wb", buffering=0)
    destination = os.fdopen(destination_write_fd, "wb", buffering=0)
    relay = PipeRelay(
        force_threaded=True,
        read_size=TS_PACKET * 4,
        write_timeout=0.1,
    )
    packets = _packet(0x71) + _packet(0x72) + _packet(0x73)

    try:
        _fill_pipe(destination_write_fd)
        relay.set_destination(destination)
        relay.set_source(source)
        source_writer.write(packets)

        deadline = time.monotonic() + 2.0
        while not relay.destination_broken and time.monotonic() < deadline:
            time.sleep(0.01)

        assert relay.destination_broken

        started = time.monotonic()
        relay.stop(timeout=0.1)
        elapsed = time.monotonic() - started

        assert elapsed <= 1.1
    finally:
        source_writer.close()
        relay.stop(timeout=0.1)
        try:
            os.close(destination_read_fd)
        except OSError:
            pass


def test_threaded_relay_reclaims_timed_out_writer_before_starting_next() -> None:
    source_read_fd, source_write_fd = os.pipe()
    source = os.fdopen(source_read_fd, "rb", buffering=0)
    source_writer = os.fdopen(source_write_fd, "wb", buffering=0)
    relay = PipeRelay(
        force_threaded=True,
        read_size=TS_PACKET * 4,
        write_timeout=0.05,
    )
    packets = _packet(0x81) + _packet(0x82) + _packet(0x83)

    try:
        relay.set_source(source)

        for _ in range(5):
            destination = _StalledDestination()
            relay.set_destination(destination)
            source_writer.write(packets)

            assert destination.write_started.wait(timeout=1.0)

            deadline = time.monotonic() + 1.0
            while not relay.destination_broken and time.monotonic() < deadline:
                time.sleep(0.01)

            assert relay.destination_broken
            assert destination.closed
            _wait_for_no_writer(relay)

        started = time.monotonic()
        relay.stop(timeout=0.1)
        elapsed = time.monotonic() - started

        assert elapsed <= 1.1
        assert len(_writer_threads(relay)) <= 1
    finally:
        source_writer.close()
        relay.stop(timeout=0.1)


def test_threaded_relay_cancels_write_that_close_does_not_unblock_and_recovers() -> None:
    source_read_fd, source_write_fd = os.pipe()
    destination_read_fd, destination_write_fd = os.pipe()
    source = os.fdopen(source_read_fd, "rb", buffering=0)
    source_writer = os.fdopen(source_write_fd, "wb", buffering=0)
    normal_destination = os.fdopen(destination_write_fd, "wb", buffering=0)
    relay = PipeRelay(
        force_threaded=True,
        read_size=TS_PACKET * 4,
        write_timeout=0.05,
    )
    packets = _packet(0x91) + _packet(0x92) + _packet(0x93)

    try:
        relay.set_source(source)

        for _ in range(3):
            stalled = _CancellationOnlyDestination()
            relay.set_destination(stalled)
            source_writer.write(packets)

            assert stalled.write_started.wait(timeout=1.0)

            deadline = time.monotonic() + 1.0
            while not relay.destination_broken and time.monotonic() < deadline:
                time.sleep(0.01)

            assert relay.destination_broken
            assert stalled.closed
            assert stalled.cancelled
            _wait_for_no_writer(relay)
            assert len(_writer_threads(relay)) <= 1

        relay.set_destination(normal_destination)
        source_writer.write(packets)

        assert _read_exact(destination_read_fd, len(packets)) == packets
        assert relay.wait_bytes_relayed(len(packets), timeout=1.0)
        assert len(_writer_threads(relay)) <= 1
    finally:
        relay.stop(timeout=0.5)
        source_writer.close()
        try:
            os.close(destination_read_fd)
        except OSError:
            pass


@pytest.mark.skipif(os.name != "nt", reason="requires real Windows overlapped named pipes")
def test_windows_overlapped_writer_is_cancelled_before_next_destination() -> None:
    source_read_fd, source_write_fd = os.pipe()
    source = os.fdopen(source_read_fd, "rb", buffering=0)
    source_writer = os.fdopen(source_write_fd, "wb", buffering=0)
    blocked_destination, blocked_reader_fd = _create_windows_overlapped_destination()
    next_destination, next_reader_fd = _create_windows_overlapped_destination()
    relay = PipeRelay(
        force_threaded=True,
        read_size=TS_PACKET * 4,
        write_timeout=2.0,
    )
    first_packets = _packet(0xA1) + _packet(0xA2) + _packet(0xA3)
    next_packets = _packet(0xB1) + _packet(0xB2) + _packet(0xB3)

    try:
        with pytest.raises(TimeoutError):
            _windows_overlapped_write(
                blocked_destination,
                b"x" * (1024 * 1024),
                timeout=0.1,
            )

        relay.set_destination(blocked_destination)
        relay.set_source(source)
        source_writer.write(first_packets)

        deadline = time.monotonic() + 2.0
        while not _writer_threads(relay) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert _writer_threads(relay)

        started = time.monotonic()
        relay.set_destination(next_destination)
        _wait_for_no_writer(relay, timeout=2.0)
        assert time.monotonic() - started < 2.0

        source_writer.write(next_packets)
        assert _read_exact(next_reader_fd, len(next_packets), timeout=2.0) == next_packets
        assert relay.wait_bytes_relayed(len(next_packets), timeout=2.0)
        assert len(_writer_threads(relay)) <= 1
    finally:
        relay.stop(timeout=1.0)
        source_writer.close()
        for fd in (blocked_reader_fd, next_reader_fd):
            try:
                os.close(fd)
            except OSError:
                pass


@pytest.mark.skipif(
    os.name != "nt",
    reason="requires a real Windows child stdout pipe with overlapped reads",
)
def test_windows_pipe_relay_reads_procs_stdout_and_stops_without_hanging() -> None:
    destination_read_fd, destination_write_fd = os.pipe()
    destination = os.fdopen(destination_write_fd, "wb", buffering=0)
    packets = _packet(0xC1) + _packet(0xC2) + _packet(0xC3)
    child_code = (
        "import os, sys, time; "
        f"os.write(sys.stdout.fileno(), {packets!r}); "
        "sys.stdout.flush(); "
        "time.sleep(30)"
    )
    proc = procs.spawn(
        [sys.executable, "-c", child_code],
        stdout=subprocess.PIPE,
    )
    assert proc.stdout is not None

    relay = PipeRelay(force_threaded=True, read_size=TS_PACKET * 4)

    try:
        relay.set_destination(destination)
        relay.set_source(proc.stdout)

        assert _read_exact(destination_read_fd, len(packets), timeout=3.0) == packets
        assert relay.wait_bytes_relayed(len(packets), timeout=3.0)

        started = time.monotonic()
        relay.set_source(None)
        relay.stop(timeout=2.0)
        elapsed = time.monotonic() - started

        assert elapsed < 3.0
        _wait_for_no_relay_threads(relay, timeout=2.0)
    finally:
        relay.stop(timeout=1.0)
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3.0)
        try:
            os.close(destination_read_fd)
        except OSError:
            pass
