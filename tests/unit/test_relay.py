from __future__ import annotations

import os
import queue
import threading
import time

from restream_router.relay import TS_PACKET, TS_SYNC_BYTE, PipeRelay, align_ts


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

    output, remainder, synced = align_ts(remainder + packets[TS_PACKET * 2 + 17 :], synced)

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
