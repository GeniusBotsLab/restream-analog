from __future__ import annotations

import os
import queue
import selectors
import threading
import time
from collections.abc import Callable
from typing import BinaryIO

TS_PACKET = 188
TS_PACKET_SIZE = TS_PACKET
TS_SYNC_BYTE = 0x47

_IS_WINDOWS = os.name == "nt"


def align_ts(buffer: bytes, synced: bool) -> tuple[bytes, bytes, bool]:
    """
    Extract aligned MPEG-TS packets from *buffer.

    A newly found sync position is accepted only after three sync bytes spaced by
    one TS packet have been observed. Once synchronization is known, complete
    packets may be returned immediately until synchronization is lost.
    """
    if not buffer:
        return b"", b"", synced

    if synced:
        complete = len(buffer) // TS_PACKET
        for packet_index in range(complete):
            offset = packet_index * TS_PACKET
            if buffer[offset] != TS_SYNC_BYTE:
                prefix = buffer[:offset]
                packets, remainder, now_synced = align_ts(buffer[offset:], False)
                return prefix + packets, remainder, now_synced

        output_size = complete * TS_PACKET
        return buffer[:output_size], buffer[output_size:], True

    search_from = 0
    while True:
        offset = buffer.find(bytes((TS_SYNC_BYTE,)), search_from)
        if offset < 0:
            return b"", b"", False

        confirmation_offset = offset + (TS_PACKET * 2)
        if confirmation_offset >= len(buffer):
            return b"", buffer[offset:], False

        if (
            buffer[offset + TS_PACKET] == TS_SYNC_BYTE
            and buffer[confirmation_offset] == TS_SYNC_BYTE
        ):
            return align_ts(buffer[offset:], True)

        search_from = offset + 1


class TSPacketAligner:
    """
    Backwards-compatible incremental aligner.

    This legacy helper retains its historical behavior. PipeRelay itself uses
    align_ts(), which performs the stricter three-sync confirmation required for
    untrusted feeder streams.
    """

    def __init__(self) -> None:
        self._buffer = bytearray()

    def reset(self) -> None:
        self._buffer.clear()

    def feed(self, data: bytes) -> bytes:
        self._buffer.extend(data)
        output = bytearray()

        while self._buffer:
            offset = self._buffer.find(bytes((TS_SYNC_BYTE,)))
            if offset < 0:
                self._buffer.clear()
                break

            if offset:
                del self._buffer[:offset]

            if len(self._buffer) < TS_PACKET:
                break

            output.extend(self._buffer[:TS_PACKET])
            del self._buffer[:TS_PACKET]

        return bytes(output)


def _windows_handle(endpoint: BinaryIO) -> int | None:
    """Return a Windows HANDLE without importing Windows modules on POSIX."""
    if not _IS_WINDOWS:
        return None

    try:
        import msvcrt

        return msvcrt.get_osfhandle(endpoint.fileno())
    except (AttributeError, OSError, ValueError):
        return None


def _cancel_windows_handle(endpoint: BinaryIO) -> None:
    """
    Cancel outstanding I/O for endpoint's HANDLE.

    CancelIoEx is intentionally used instead of CancelIo: the relay thread is
    not necessarily the thread that issued ReadFile or WriteFile.
    """
    handle = _windows_handle(endpoint)
    if handle is None:
        return

    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CancelIoEx.argtypes = (wintypes.HANDLE, ctypes.c_void_p)
        kernel32.CancelIoEx.restype = wintypes.BOOL
        kernel32.CancelIoEx(wintypes.HANDLE(handle), None)
    except (AttributeError, OSError):
        pass


def _windows_overlapped_read(
    endpoint: BinaryIO,
    size: int,
    timeout: float | None = None,
    cancellation: threading.Event | None = None,
) -> bytes:
    """
    Read bytes using overlapped Win32 I/O.

    A real Windows pipe endpoint created with FILE_FLAG_OVERLAPPED must not be
    read through Python's CRT-backed ``read()`` path. This function owns the
    OVERLAPPED event and waits for completion explicitly. Cancellation and
    timeout cancel the specific outstanding ReadFile before its event, buffer,
    and OVERLAPPED storage are released.

    A zero-byte successful read is EOF and is returned as b"".
    """
    handle = _windows_handle(endpoint)
    if handle is None:
        raise OSError("source has no Windows handle")

    import ctypes
    from ctypes import wintypes

    ERROR_IO_PENDING = 997
    ERROR_OPERATION_ABORTED = 995
    INFINITE = 0xFFFFFFFF
    WAIT_OBJECT_0 = 0
    WAIT_TIMEOUT = 258

    class OVERLAPPED(ctypes.Structure):
        _fields_ = [
            ("Internal", ctypes.c_void_p),
            ("InternalHigh", ctypes.c_void_p),
            ("Offset", wintypes.DWORD),
            ("OffsetHigh", wintypes.DWORD),
            ("hEvent", wintypes.HANDLE),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateEventW.argtypes = (
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.BOOL,
        wintypes.LPCWSTR,
    )
    kernel32.CreateEventW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.ReadFile.argtypes = (
        wintypes.HANDLE,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(OVERLAPPED),
    )
    kernel32.ReadFile.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetOverlappedResult.argtypes = (
        wintypes.HANDLE,
        ctypes.POINTER(OVERLAPPED),
        ctypes.POINTER(wintypes.DWORD),
        wintypes.BOOL,
    )
    kernel32.GetOverlappedResult.restype = wintypes.BOOL
    kernel32.CancelIoEx.argtypes = (wintypes.HANDLE, ctypes.c_void_p)
    kernel32.CancelIoEx.restype = wintypes.BOOL

    read_size = max(0, size)
    event = kernel32.CreateEventW(None, True, False, None)
    if not event:
        raise ctypes.WinError(ctypes.get_last_error())

    try:
        overlap = OVERLAPPED()
        overlap.hEvent = event
        transferred = wintypes.DWORD()
        buffer = ctypes.create_string_buffer(read_size)

        ctypes.set_last_error(0)
        completed = kernel32.ReadFile(
            wintypes.HANDLE(handle),
            buffer,
            read_size,
            ctypes.byref(transferred),
            ctypes.byref(overlap),
        )

        if completed:
            return buffer.raw[: transferred.value]

        error = ctypes.get_last_error()
        if error != ERROR_IO_PENDING:
            if error == ERROR_OPERATION_ABORTED and (
                cancellation is None or cancellation.is_set()
            ):
                return b""
            raise ctypes.WinError(error)

        deadline = (
            None if timeout is None else time.monotonic() + max(0.0, timeout)
        )
        cancelled = False
        timed_out = False

        while True:
            if cancellation is not None and cancellation.is_set():
                cancelled = True
            elif deadline is not None and time.monotonic() >= deadline:
                timed_out = True

            if cancelled or timed_out:
                kernel32.CancelIoEx(wintypes.HANDLE(handle), ctypes.byref(overlap))
                kernel32.WaitForSingleObject(event, INFINITE)
                break

            if deadline is None:
                wait_ms = 50
            else:
                remaining = deadline - time.monotonic()
                wait_ms = max(1, min(50, int(remaining * 1000)))

            wait_result = kernel32.WaitForSingleObject(event, wait_ms)
            if wait_result == WAIT_OBJECT_0:
                break
            if wait_result == WAIT_TIMEOUT:
                continue
            raise OSError(f"WaitForSingleObject failed: {wait_result}")

        if not kernel32.GetOverlappedResult(
            wintypes.HANDLE(handle),
            ctypes.byref(overlap),
            ctypes.byref(transferred),
            False,
        ):
            error = ctypes.get_last_error()
            if error == ERROR_OPERATION_ABORTED and (
                cancelled or (cancellation is not None and cancellation.is_set())
            ):
                return b""
            if timed_out:
                raise TimeoutError("Windows source read timed out")
            if error == ERROR_OPERATION_ABORTED:
                raise BrokenPipeError("Windows source read cancelled")
            raise ctypes.WinError(error)

        if timed_out:
            raise TimeoutError("Windows source read timed out")
        if cancelled:
            return b""

        return buffer.raw[: transferred.value]
    finally:
        kernel32.CloseHandle(event)


def _windows_overlapped_write(
    endpoint: BinaryIO,
    data: bytes,
    timeout: float,
) -> int:
    """
    Write data using overlapped Win32 I/O.

    The timeout is enforced by WaitForSingleObject. On timeout CancelIoEx is
    issued before returning, so a blocked pipe write cannot retain the sole
    relay writer indefinitely. This function is called only for real Windows
    file objects with a fileno().
    """
    handle = _windows_handle(endpoint)
    if handle is None:
        raise OSError("destination has no Windows handle")

    import ctypes
    from ctypes import wintypes

    ERROR_IO_PENDING = 997
    ERROR_OPERATION_ABORTED = 995
    INFINITE = 0xFFFFFFFF
    WAIT_OBJECT_0 = 0
    WAIT_TIMEOUT = 258

    class OVERLAPPED(ctypes.Structure):
        _fields_ = [
            ("Internal", ctypes.c_void_p),
            ("InternalHigh", ctypes.c_void_p),
            ("Offset", wintypes.DWORD),
            ("OffsetHigh", wintypes.DWORD),
            ("hEvent", wintypes.HANDLE),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateEventW.argtypes = (
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.BOOL,
        wintypes.LPCWSTR,
    )
    kernel32.CreateEventW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.WriteFile.argtypes = (
        wintypes.HANDLE,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(OVERLAPPED),
    )
    kernel32.WriteFile.restype = wintypes.BOOL
    kernel32.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetOverlappedResult.argtypes = (
        wintypes.HANDLE,
        ctypes.POINTER(OVERLAPPED),
        wintypes.POINTER(wintypes.DWORD),
        wintypes.BOOL,
    )
    kernel32.GetOverlappedResult.restype = wintypes.BOOL
    kernel32.CancelIoEx.argtypes = (wintypes.HANDLE, ctypes.c_void_p)
    kernel32.CancelIoEx.restype = wintypes.BOOL

    deadline = time.monotonic() + max(0.0, timeout)
    written_total = 0

    while written_total < len(data):
        event = kernel32.CreateEventW(None, True, False, None)
        if not event:
            raise ctypes.WinError(ctypes.get_last_error())

        try:
            overlap = OVERLAPPED()
            overlap.hEvent = event
            transferred = wintypes.DWORD()
            remaining = data[written_total:]
            buffer = ctypes.create_string_buffer(remaining)

            ctypes.set_last_error(0)
            completed = kernel32.WriteFile(
                wintypes.HANDLE(handle),
                buffer,
                len(remaining),
                ctypes.byref(transferred),
                ctypes.byref(overlap),
            )
            if not completed:
                error = ctypes.get_last_error()
                if error != ERROR_IO_PENDING:
                    raise ctypes.WinError(error)

                remaining_seconds = deadline - time.monotonic()
                timeout_ms = max(0, int(remaining_seconds * 1000))
                wait_result = kernel32.WaitForSingleObject(event, timeout_ms)

                if wait_result == WAIT_TIMEOUT:
                    kernel32.CancelIoEx(wintypes.HANDLE(handle), ctypes.byref(overlap))
                    kernel32.WaitForSingleObject(event, INFINITE)
                    raise TimeoutError("Windows destination write timed out")

                if wait_result != WAIT_OBJECT_0:
                    raise OSError(f"WaitForSingleObject failed: {wait_result}")

                if not kernel32.GetOverlappedResult(
                    wintypes.HANDLE(handle),
                    ctypes.byref(overlap),
                    ctypes.byref(transferred),
                    False,
                ):
                    error = ctypes.get_last_error()
                    if error == ERROR_OPERATION_ABORTED:
                        raise BrokenPipeError("Windows destination write cancelled")
                    raise ctypes.WinError(error)

            if transferred.value <= 0:
                raise BrokenPipeError("Windows destination accepted no data")
            written_total += transferred.value
        finally:
            kernel32.CloseHandle(event)

    return written_total


class PipeRelay:
    """
    Relay aligned MPEG-TS from one pipe into another.

    Replacing either endpoint closes the previous endpoint owned by the relay.
    POSIX uses non-blocking descriptors and selectors.

    Windows uses daemon reader and writer workers because pipe read/write calls
    can block. There is at most one outstanding writer per relay. Windows file
    handles use overlapped ReadFile/WriteFile and CancelIoEx; test/custom
    endpoints may provide cancel_io() for equivalent cooperative cancellation.
    """

    def __init__(
        self,
        name: str = "mpegts-pipe-relay",
        log: Callable[[str, str], None] | None = None,
        *,
        on_destination_broken: Callable[[], None] | None = None,
        read_size: int = TS_PACKET * 128,
        force_threaded: bool | None = None,
        write_timeout: float = 3.0,
    ) -> None:
        self._name = name
        self._log = log or (lambda _level, _message: None)
        self._on_destination_broken = on_destination_broken
        self._read_size = read_size
        self._write_timeout = max(0.0, write_timeout)
        self._threaded = _IS_WINDOWS if force_threaded is None else force_threaded

        self._condition = threading.Condition()
        self._source: BinaryIO | None = None
        self._destination: BinaryIO | None = None
        self._source_generation = 0
        self._destination_generation = 0
        self._stopping = False
        self._started = False
        self._thread: threading.Thread | None = None
        self._bytes_relayed = 0
        self._destination_broken = False

        self._windows_blocks: queue.Queue[tuple[BinaryIO, int, bytes]] = queue.Queue(
            maxsize=16
        )
        self._windows_reader_cancellations: dict[int, threading.Event] = {}
        self._windows_reader_sources: dict[int, BinaryIO] = {}

        self._wake_read: int | None = None
        self._wake_write: int | None = None
        if not self._threaded:
            self._wake_read, self._wake_write = os.pipe()
            os.set_blocking(self._wake_read, False)
            os.set_blocking(self._wake_write, False)

        self.start()

    @property
    def bytes_relayed(self) -> int:
        with self._condition:
            return self._bytes_relayed

    @property
    def destination_broken(self) -> bool:
        with self._condition:
            return self._destination_broken

    def wait_bytes_relayed(self, count: int, timeout: float | None = None) -> bool:
        with self._condition:
            return self._condition.wait_for(
                lambda: self._bytes_relayed >= count,
                timeout=timeout,
            )

    def start(self) -> None:
        with self._condition:
            if self._started:
                return
            self._started = True
            self._thread = threading.Thread(
                target=self._run,
                name=self._name,
                daemon=True,
            )
            self._thread.start()

    def set_source(self, source: BinaryIO | None) -> None:
        with self._condition:
            old_source = self._source
            self._cancel_windows_readers_locked()
            self._source = source
            self._source_generation += 1
            self._condition.notify_all()

        if old_source is not None and old_source is not source:
            self._close_endpoint(old_source)
        self._wake()

    def set_destination(self, destination: BinaryIO | None) -> None:
        with self._condition:
            old_destination = self._destination
            self._destination = destination
            self._destination_generation += 1
            if destination is not None:
                self._destination_broken = False
            self._condition.notify_all()

        if old_destination is not None and old_destination is not destination:
            self._cancel_windows_write(old_destination)
        self._wake()

    def stop(self, timeout: float = 3.0) -> None:
        with self._condition:
            if self._stopping:
                thread = self._thread
            else:
                self._stopping = True
                source = self._source
                destination = self._destination
                self._source = None
                self._destination = None
                self._source_generation += 1
                self._destination_generation += 1
                self._cancel_windows_readers_locked()
                self._condition.notify_all()
                thread = self._thread

                if source is not None:
                    self._close_endpoint(source)
                if destination is not None and destination is not source:
                    self._cancel_windows_write(destination)

        self._wake()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=max(0.0, timeout))

        if not self._threaded and thread is not None and not thread.is_alive():
            self._close_wakeup()

    def _wake(self) -> None:
        if self._wake_write is None:
            return
        try:
            os.write(self._wake_write, b"\x00")
        except (BlockingIOError, OSError):
            pass

    def _drain_wakeup(self) -> None:
        if self._wake_read is None:
            return
        try:
            while os.read(self._wake_read, 4096):
                pass
        except (BlockingIOError, OSError):
            pass

    def _close_wakeup(self) -> None:
        for attribute in ("_wake_read", "_wake_write"):
            fd = getattr(self, attribute)
            if fd is None:
                continue
            setattr(self, attribute, None)
            try:
                os.close(fd)
            except OSError:
                pass

    @staticmethod
    def _close_endpoint(endpoint: BinaryIO) -> None:
        try:
            endpoint.close()
        except (OSError, ValueError):
            pass

    @staticmethod
    def _fileno(endpoint: BinaryIO) -> int | None:
        try:
            return endpoint.fileno()
        except (AttributeError, OSError, ValueError):
            return None

    def _cancel_windows_read(self, source: BinaryIO) -> None:
        """Cancel a reader before its endpoint is closed or replaced."""
        _cancel_windows_handle(source)

        cancel_io = getattr(source, "cancel_io", None)
        if cancel_io is not None:
            try:
                cancel_io()
            except (OSError, ValueError):
                pass

    def _cancel_windows_write(self, destination: BinaryIO) -> None:
        """
        Single cancellation path for threaded destination writes.

        Closing a pipe from another thread is not sufficient on Windows. First
        cancel native outstanding I/O, then give test/custom endpoints a chance
        to cancel cooperatively, and only then close the endpoint.
        """
        _cancel_windows_handle(destination)

        cancel_io = getattr(destination, "cancel_io", None)
        if cancel_io is not None:
            try:
                cancel_io()
            except (OSError, ValueError):
                pass

        self._close_endpoint(destination)

    def _stopped(self) -> bool:
        with self._condition:
            return self._stopping

    def _source_snapshot(self) -> tuple[BinaryIO | None, int]:
        with self._condition:
            return self._source, self._source_generation

    def _destination_snapshot(self) -> tuple[BinaryIO | None, int]:
        with self._condition:
            return self._destination, self._destination_generation

    def _source_is_current(self, source: BinaryIO, generation: int) -> bool:
        with self._condition:
            return (
                not self._stopping
                and self._source is source
                and self._source_generation == generation
            )

    def _destination_is_current(self, destination: BinaryIO, generation: int) -> bool:
        with self._condition:
            return (
                not self._stopping
                and self._destination is destination
                and self._destination_generation == generation
            )

    def _cancel_windows_readers_locked(self) -> None:
        for generation, cancellation in self._windows_reader_cancellations.items():
            cancellation.set()
            source = self._windows_reader_sources.get(generation)
            if source is not None:
                self._cancel_windows_read(source)
        self._windows_reader_cancellations.clear()
        self._windows_reader_sources.clear()

    def _mark_destination_broken(self, destination: BinaryIO) -> None:
        callback: Callable[[], None] | None = None
        was_current = False
        with self._condition:
            if self._destination is destination:
                was_current = True
                self._destination = None
                self._destination_generation += 1
                self._destination_broken = True
                callback = self._on_destination_broken
                self._condition.notify_all()

        if not was_current:
            return

        self._cancel_windows_write(destination)
        self._wake()
        try:
            self._log("warning", f"{self._name}: destination pipe is broken")
        except Exception:
            pass
        if callback is not None:
            try:
                callback()
            except Exception:
                pass

    def _run(self) -> None:
        if self._threaded:
            self._run_windows()
        else:
            self._run_posix()

    def _run_posix(self) -> None:
        remainder = b""
        synced = False
        active_source_generation = -1
        pending = b""
        pending_destination: BinaryIO | None = None
        pending_destination_generation = -1

        while not self._stopped():
            source, source_generation = self._source_snapshot()
            if source_generation != active_source_generation:
                remainder = b""
                synced = False
                active_source_generation = source_generation

            if (
                pending
                and (
                    pending_destination is None
                    or not self._destination_is_current(
                        pending_destination, pending_destination_generation
                    )
                )
            ):
                pending = b""
                pending_destination = None

            source_fd = self._fileno(source) if source is not None else None
            destination_fd = (
                self._fileno(pending_destination) if pending_destination is not None else None
            )

            if source_fd is not None:
                try:
                    os.set_blocking(source_fd, False)
                except OSError:
                    pass
            if destination_fd is not None:
                try:
                    os.set_blocking(destination_fd, False)
                except OSError:
                    pass

            with selectors.DefaultSelector() as selector:
                if self._wake_read is not None:
                    try:
                        selector.register(self._wake_read, selectors.EVENT_READ, "wake")
                    except OSError:
                        pass
                if source_fd is not None and not pending:
                    try:
                        selector.register(source_fd, selectors.EVENT_READ, "source")
                    except OSError:
                        pass
                if destination_fd is not None and pending:
                    try:
                        selector.register(destination_fd, selectors.EVENT_WRITE, "destination")
                    except OSError:
                        pass

                events = selector.select(timeout=0.2)

            if not events:
                continue

            for key, _mask in events:
                if key.data == "wake":
                    self._drain_wakeup()
                    continue

                if key.data == "source" and source is not None:
                    try:
                        data = os.read(source_fd, self._read_size)
                    except (BlockingIOError, InterruptedError):
                        continue
                    except OSError:
                        data = b""

                    if not self._source_is_current(source, source_generation):
                        continue
                    if not data:
                        threading.Event().wait(0.05)
                        continue

                    packets, remainder, synced = align_ts(remainder + data, synced)
                    if not packets:
                        continue

                    destination, destination_generation = self._destination_snapshot()
                    if destination is not None:
                        pending = packets
                        pending_destination = destination
                        pending_destination_generation = destination_generation

                elif key.data == "destination" and pending_destination is not None:
                    try:
                        written = os.write(destination_fd, pending)
                    except (BlockingIOError, InterruptedError):
                        continue
                    except (BrokenPipeError, OSError):
                        self._mark_destination_broken(pending_destination)
                        pending = b""
                        pending_destination = None
                        continue

                    if written > 0:
                        with self._condition:
                            self._bytes_relayed += written
                            self._condition.notify_all()
                        pending = pending[written:]
                    if not pending:
                        pending_destination = None

    def _run_windows_reader(
        self,
        source: BinaryIO,
        generation: int,
        cancellation: threading.Event,
    ) -> None:
        remainder = b""
        synced = False
        source_has_fileno = self._fileno(source) is not None

        try:
            while not cancellation.is_set() and not self._stopped():
                try:
                    if _IS_WINDOWS and source_has_fileno:
                        data = _windows_overlapped_read(
                            source,
                            self._read_size,
                            cancellation=cancellation,
                        )
                    else:
                        data = source.read(self._read_size)
                except (BrokenPipeError, OSError, ValueError, TimeoutError):
                    break

                if cancellation.is_set() or not self._source_is_current(source, generation):
                    break
                if not data:
                    cancellation.wait(0.05)
                    continue

                packets, remainder, synced = align_ts(remainder + data, synced)
                if not packets:
                    continue

                self._queue_windows_block(source, generation, packets)
        finally:
            with self._condition:
                if self._windows_reader_cancellations.get(generation) is cancellation:
                    del self._windows_reader_cancellations[generation]
                    self._windows_reader_sources.pop(generation, None)

    def _queue_windows_block(
        self,
        source: BinaryIO,
        generation: int,
        packets: bytes,
    ) -> None:
        item = (source, generation, packets)
        while not self._stopped() and self._source_is_current(source, generation):
            try:
                self._windows_blocks.put_nowait(item)
                return
            except queue.Full:
                try:
                    self._windows_blocks.get_nowait()
                except queue.Empty:
                    pass

    def _run_windows_write(
        self,
        destination: BinaryIO,
        destination_generation: int,
        packets: bytes,
        completed: threading.Event,
        result: dict[str, BaseException | None],
    ) -> None:
        try:
            if _IS_WINDOWS and self._fileno(destination) is not None:
                _windows_overlapped_write(destination, packets, self._write_timeout)
            else:
                destination.write(packets)
                flush = getattr(destination, "flush", None)
                if flush is not None:
                    flush()

            with self._condition:
                if (
                    not self._stopping
                    and self._destination is destination
                    and self._destination_generation == destination_generation
                ):
                    self._bytes_relayed += len(packets)
                    self._condition.notify_all()
        except (BrokenPipeError, OSError, ValueError, TimeoutError) as exc:
            result["error"] = exc
        finally:
            completed.set()

    def _start_windows_reader_if_needed(self) -> None:
        source, generation = self._source_snapshot()
        if source is None:
            return

        with self._condition:
            if (
                self._stopping
                or self._source is not source
                or self._source_generation != generation
                or generation in self._windows_reader_cancellations
            ):
                return

            cancellation = threading.Event()
            self._windows_reader_cancellations[generation] = cancellation
            self._windows_reader_sources[generation] = source

        threading.Thread(
            target=self._run_windows_reader,
            args=(source, generation, cancellation),
            name=f"{self._name}-reader-{generation}",
            daemon=True,
        ).start()

    def _run_windows(self) -> None:
        writer: threading.Thread | None = None
        writer_completed: threading.Event | None = None
        writer_result: dict[str, BaseException | None] | None = None
        writer_destination: BinaryIO | None = None
        writer_generation = -1
        writer_deadline = 0.0

        while not self._stopped():
            self._start_windows_reader_if_needed()

            if writer is not None:
                if writer_completed is not None and writer_completed.is_set():
                    writer.join(timeout=0)
                    if (
                        writer_result is not None
                        and writer_result["error"] is not None
                        and writer_destination is not None
                    ):
                        self._mark_destination_broken(writer_destination)
                    writer = None
                    writer_completed = None
                    writer_result = None
                    writer_destination = None
                    writer_generation = -1
                    continue

                if writer_destination is not None and (
                    not self._destination_is_current(
                        writer_destination, writer_generation
                    )
                    or time.monotonic() >= writer_deadline
                ):
                    if self._destination_is_current(
                        writer_destination, writer_generation
                    ):
                        self._mark_destination_broken(writer_destination)
                    else:
                        self._cancel_windows_write(writer_destination)

                    # Never start another writer until CancelIoEx/cancel_io has
                    # made this writer exit and its completion is observed.
                    writer.join(timeout=0.05)

                if writer_completed is not None:
                    writer_completed.wait(0.01)
                continue

            try:
                source, source_generation, packets = self._windows_blocks.get(
                    timeout=0.05
                )
            except queue.Empty:
                continue

            if not self._source_is_current(source, source_generation):
                continue

            destination, destination_generation = self._destination_snapshot()
            if destination is None:
                continue

            writer_completed = threading.Event()
            writer_result = {"error": None}
            writer_destination = destination
            writer_generation = destination_generation
            writer_deadline = time.monotonic() + self._write_timeout
            writer = threading.Thread(
                target=self._run_windows_write,
                args=(
                    destination,
                    destination_generation,
                    packets,
                    writer_completed,
                    writer_result,
                ),
                name=f"{self._name}-writer",
                daemon=True,
            )
            writer.start()
