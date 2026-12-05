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
    Extract aligned MPEG-TS packets from *buffer*.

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
            # Keep the possible packet start and wait for confirmation.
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


class PipeRelay:
    """
    Relay aligned MPEG-TS from one pipe into another.

    Replacing either endpoint closes the previous endpoint owned by the relay.
    POSIX uses non-blocking descriptors and selectors.

    Windows uses daemon reader and writer workers because pipe read/write calls
    can block and closing an endpoint from another thread does not reliably
    interrupt them. Each source reader publishes aligned blocks to a bounded
    queue; when the queue is full, older blocks are discarded. Replaced source
    readers are cancelled and their later data is ignored. A blocked writer is
    considered broken after ``write_timeout`` and is left as a daemon until the
    feeder/program process is terminated and its pipe closes.

    Supervisor ordering on Windows is important: first terminate the process
    owning a feeder/program pipe, then call set_source() or stop(). This closes
    the pipe in its owning process and allows blocked daemon workers to exit.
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

        self._wake_read: int | None = None
        self._wake_write: int | None = None
        if not self._threaded:
            self._wake_read, self._wake_write = os.pipe()
            os.set_blocking(self._wake_read, False)
            os.set_blocking(self._wake_write, False)

        # Existing callers historically relied on construction starting relay.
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
        """Wait until at least *count* bytes have been relayed."""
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
            self._close_endpoint(old_destination)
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
                    self._close_endpoint(destination)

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
        for cancellation in self._windows_reader_cancellations.values():
            cancellation.set()
        self._windows_reader_cancellations.clear()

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

        self._close_endpoint(destination)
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
                        # EOF pipes remain selector-readable; avoid a busy loop.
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

        try:
            while not cancellation.is_set() and not self._stopped():
                try:
                    data = source.read(self._read_size)
                except (OSError, ValueError):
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
        except (BrokenPipeError, OSError, ValueError) as exc:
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

        threading.Thread(
            target=self._run_windows_reader,
            args=(source, generation, cancellation),
            name=f"{self._name}-reader-{generation}",
            daemon=True,
        ).start()

    def _run_windows(self) -> None:
        while not self._stopped():
            self._start_windows_reader_if_needed()

            try:
                source, source_generation, packets = self._windows_blocks.get(timeout=0.05)
            except queue.Empty:
                continue

            if not self._source_is_current(source, source_generation):
                continue

            destination, destination_generation = self._destination_snapshot()
            if destination is None:
                continue

            completed = threading.Event()
            result: dict[str, BaseException | None] = {"error": None}
            threading.Thread(
                target=self._run_windows_write,
                args=(
                    destination,
                    destination_generation,
                    packets,
                    completed,
                    result,
                ),
                name=f"{self._name}-writer-{destination_generation}",
                daemon=True,
            ).start()

            deadline = time.monotonic() + self._write_timeout
            while not completed.wait(0.01):
                if self._stopped():
                    return
                if not self._destination_is_current(destination, destination_generation):
                    break
                if time.monotonic() >= deadline:
                    self._mark_destination_broken(destination)
                    break

            if not completed.is_set():
                continue
            if result["error"] is not None:
                self._mark_destination_broken(destination)
                continue
