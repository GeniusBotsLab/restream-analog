from __future__ import annotations

import json
import os
import queue
import re
import secrets
import signal
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from . import procs
from .commands import (
    feeder_fallback_argv,
    feeder_live_argv,
    masked_argv,
    output_argv,
    parse_progress,
    program_argv,
    progress_path,
)
from .config import RouterConfig, config_warnings, load_config
from .mediamtx import render_mediamtx
from .panel import start_panel, stop_panel
from .relay import PipeRelay

_URL_SECRET = re.compile(r"[a-z][a-z0-9+.-]*://[^\s\"']+", re.IGNORECASE)
_VIDEO_TRACK_MARKERS = (
    "video",
    "h264",
    "hevc",
    "h265",
    "av1",
    "vp8",
    "vp9",
    "mpeg4",
    "mpeg-4",
)

_BACKOFF_MIN = 1.0
_BACKOFF_MAX = 30.0
_BACKOFF_RESET_SECONDS = 60.0
_LIVE_HYSTERESIS_POLLS = 2
_FALLBACK_HYSTERESIS_POLLS = 3
_LIVE_FLAP_DELAYS = (5.0, 10.0, 30.0)
_LIVE_FLAP_STARTUP_SECONDS = 10.0
_LIVE_FLAP_STABLE_SECONDS = 60.0
_PROGRAM_WATCHDOG_GRACE_SECONDS = 20.0
_PROGRAM_WATCHDOG_TIMEOUT = 15.0


class RouterSupervisor:
    def __init__(
        self,
        config: RouterConfig,
        *,
        env_file: str | None = None,
    ) -> None:
        self.config = config
        self.env_file = env_file

        self.children: dict[str, subprocess.Popen] = {}
        self._launched_argv: dict[str, list[str]] = {}
        self.started_at: dict[str, float] = {}
        self.backoff: dict[str, tuple[float, float]] = {}
        self.restarts: dict[str, int] = {}
        self.last_exit: dict[str, int | None] = {}
        self.last_error: dict[str, str | None] = {}

        self.mode: dict[str, str] = {}
        self.mode_since: dict[str, int] = {}
        self.switches: dict[str, int] = {}
        self.ready_count: dict[str, int] = {}
        self.bad_count: dict[str, int] = {}
        self.manual_stopped: set[str] = set()

        self.relays: dict[str, PipeRelay] = {}
        self._relay_broken_program: set[str] = set()
        self._program_watchdog: dict[str, dict[str, float | int | None]] = {}
        self._live_flap: dict[str, dict[str, float | int]] = {}
        self._path_stats: dict[str, tuple[float, int, int | None, int | None]] = {}
        self._path_rates: dict[str, tuple[float | None, float | None]] = {}
        self._path_cache: dict[str, dict[str, Any] | None] = {}
        self._dead_feeders: set[str] = set()

        self._control_queue: queue.Queue[tuple[str, str]] = queue.Queue()
        self.stopping = False
        self.started_wallclock = int(time.time())
        self._supervisor_log: Any = None
        self._panel_server: Any = None
        self._panel_token_path: Path | None = None

    def _log(self, level: str, message: str) -> None:
        message = self._mask_text(message)
        line = f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')} {level}: {message}"
        print(line, flush=True)
        if self._supervisor_log is not None:
            try:
                self._supervisor_log.write((line + "\n").encode("utf-8", errors="replace"))
            except OSError:
                pass

    def _mask_text(self, message: str) -> str:
        return _URL_SECRET.sub("<stream-url>", message)

    def _output_url(self, output: dict[str, Any]) -> str:
        return self.config.env.get(output["url_env"], "")

    def _redact_values(self) -> list[str]:
        values: set[str] = set()

        for output in self.config.outputs:
            value = self.config.env.get(output.get("url_env", ""), "")
            if value:
                values.add(value)

        def collect_input_secret_envs(value: object, key: str = "") -> None:
            if isinstance(value, dict):
                for child_key, child_value in value.items():
                    collect_input_secret_envs(child_value, str(child_key))
                return

            if not isinstance(value, str) or not key.lower().endswith("_env"):
                return

            key_lower = key.lower()
            if any(
                marker in key_lower
                for marker in ("url", "pass", "password", "secret", "token", "key")
            ):
                secret = self.config.env.get(value, "")
                if secret:
                    values.add(secret)

        for item in self.config.inputs:
            collect_input_secret_envs(item)

        return sorted(values, key=len, reverse=True)

    def _output_items(self) -> dict[str, dict[str, Any]]:
        return {item["id"]: item for item in self.config.outputs}

    def _route_pairs(self) -> set[tuple[str, str]]:
        return {
            (route["input"], output_id)
            for route in self.config.routes
            for output_id in route["outputs"]
        }

    def _ensure_relay(self, ident: str) -> PipeRelay:
        relay = self.relays.get(ident)
        if relay is None:
            relay = PipeRelay(
                name=f"relay:{ident}",
                log=lambda level, message: self._log(level.upper(), message),
                on_destination_broken=lambda ident=ident: self._relay_broken_program.add(
                    ident
                ),
            )
            self.relays[ident] = relay
        return relay

    def _process_log_path(self, name: str) -> Path:
        return Path(self.config.paths["log_dir"]) / f"{name.replace(':', '--')}.log"

    def _ensure_progress_dir(self) -> None:
        (Path(self.config.paths["state_dir"]) / "progress").mkdir(
            parents=True,
            exist_ok=True,
        )

    def _start(self, name: str, argv: list[str]) -> None:
        log_path = self._process_log_path(name)
        stdin: Any = subprocess.DEVNULL
        stdout: Any = subprocess.DEVNULL

        if name.startswith("feeder:"):
            stdout = subprocess.PIPE
        elif name.startswith("program:"):
            stdin = subprocess.PIPE

        if name.startswith(("feeder:", "program:", "output:")):
            self._ensure_progress_dir()

        process = procs.spawn(
            argv,
            log_path,
            stdin=stdin,
            stdout=stdout,
            redact=self._redact_values(),
            env=self.config.env,
        )
        self._launched_argv[name] = list(argv)
        self.children[name] = process
        self.started_at[name] = time.monotonic()
        self.last_exit[name] = None
        self.last_error[name] = None

        if name.startswith("feeder:"):
            self._dead_feeders.discard(name)

        if name.startswith("program:"):
            ident = name.split(":", 1)[1]
            self._ensure_relay(ident).set_destination(process.stdin)
            self._reset_program_watchdog_grace(ident)

        if name.startswith("feeder:"):
            ident = name.split(":", 1)[1]
            self._ensure_relay(ident).set_source(process.stdout)

    def _alive(self, name: str) -> bool:
        process = self.children.get(name)
        return process is not None and process.poll() is None

    def _terminate(self, name: str) -> None:
        process = self.children.get(name)
        if process is None:
            return

        if name.startswith("feeder:"):
            ident = name.split(":", 1)[1]
            relay = self.relays.get(ident)
            if relay is not None:
                relay.set_source(None)

        if name.startswith("program:"):
            ident = name.split(":", 1)[1]
            relay = self.relays.get(ident)
            if relay is not None:
                relay.set_destination(None)

        if process.poll() is None:
            try:
                result = procs.terminate(process)
            except OSError:
                result = process.poll()
        else:
            result = process.poll()

        self.last_exit[name] = result

    def _record_dead_process(self, name: str) -> None:
        process = self.children.get(name)
        if process is None:
            return
        code = process.poll()
        if code is None:
            return
        self.last_exit[name] = code
        if name.startswith("feeder:"):
            self.last_error[name] = self._feeder_error_category(name, code)
        else:
            self.last_error[name] = f"exit-code {code}"

    def _feeder_error_category(self, name: str, code: int | None) -> str:
        try:
            text = self._process_log_path(name).read_text(
                encoding="utf-8",
                errors="replace",
            )[-65536:].lower()
        except OSError:
            text = ""

        if any(
            message in text
            for message in (
                "failed to open progress url",
                "error parsing global options",
            )
        ):
            return "config-error"
        if any(word in text for word in ("401", "403", "unauthorized", "authentication")):
            return "auth"
        if any(word in text for word in ("404", "not found", "no such file")):
            return "not-found"
        if any(word in text for word in ("decoder", "invalid data", "corrupt", "decode")):
            return "decoder"
        if any(word in text for word in ("i/o error", "connection", "timed out", "network")):
            return "io-error"
        if code is not None:
            return f"exit-code {code}"
        return "io-error"

    def _path_data(self, path_name: str) -> dict[str, Any] | None:
        api_port = self.config.network["api_port"]
        encoded = path_name.replace("/", "%2F")
        url = f"http://127.0.0.1:{api_port}/v3/paths/get/{encoded}"
        try:
            with urlopen(url, timeout=1) as response:
                data = json.load(response)
        except HTTPError:
            return None
        except (URLError, OSError, ValueError, json.JSONDecodeError):
            return None
        return data if isinstance(data, dict) else None

    @staticmethod
    def _online(data: dict[str, Any] | None) -> bool:
        if not data:
            return False
        return data.get("online", data.get("ready", data.get("available"))) is True

    @staticmethod
    def _track_is_video(track: object) -> bool:
        if isinstance(track, str):
            text = track.lower()
        else:
            text = json.dumps(track, ensure_ascii=False).lower()
        return any(marker in text for marker in _VIDEO_TRACK_MARKERS)

    def _has_video(self, data: dict[str, Any]) -> bool:
        present = False
        for key in ("tracks", "tracks2"):
            if key not in data:
                continue
            present = True
            tracks = data.get(key)
            if isinstance(tracks, list) and any(
                self._track_is_video(track) for track in tracks
            ):
                return True
        return not present

    @staticmethod
    def _bytes(data: dict[str, Any], *keys: str) -> int | None:
        for key in keys:
            value = data.get(key)
            if isinstance(value, bool):
                continue
            try:
                parsed = int(value)
            except (TypeError, ValueError):
                continue
            if parsed >= 0:
                return parsed
        return None

    def _update_path_stats(
        self,
        path_name: str,
        data: dict[str, Any] | None,
    ) -> tuple[float | None, float | None]:
        if data is None:
            return None, None

        now = time.monotonic()
        received = self._bytes(data, "bytesReceived", "inboundBytes")
        sent = self._bytes(data, "bytesSent", "outboundBytes")
        old = self._path_stats.get(path_name)
        if old is not None and now - old[0] < 1.0:
            return self._path_rates.get(path_name, (None, None))

        self._path_stats[path_name] = (now, 0, received, sent)
        if old is None:
            return None, None

        old_time, _, old_received, old_sent = old
        elapsed = now - old_time
        if elapsed <= 0:
            return self._path_rates.get(path_name, (None, None))

        def rate(current: int | None, previous: int | None) -> float | None:
            if current is None or previous is None or current < previous:
                return None
            return round((current - previous) * 8 / elapsed / 1000, 2)

        rates = (rate(received, old_received), rate(sent, old_sent))
        self._path_rates[path_name] = rates
        return rates

    def _wanted_mode(self, ident: str, data: dict[str, Any] | None) -> str:
        live = bool(data and self._online(data) and self._has_video(data))
        if live:
            self.ready_count[ident] = self.ready_count.get(ident, 0) + 1
            self.bad_count[ident] = 0
        else:
            self.ready_count[ident] = 0
            self.bad_count[ident] = self.bad_count.get(ident, 0) + 1
        current = self.mode.get(ident, "fallback")
        if current != "live" and self.ready_count[ident] >= _LIVE_HYSTERESIS_POLLS:
            return "live"
        if current == "live" and self.bad_count[ident] >= _FALLBACK_HYSTERESIS_POLLS:
            return "fallback"
        return current

    def _live_retry_allowed(self, ident: str) -> bool:
        state = self._live_flap.get(ident)
        return state is None or time.monotonic() >= float(state["retry_at"])

    def _handle_live_feeder_death(self, ident: str, name: str) -> None:
        now = time.monotonic()
        uptime = now - self.started_at.get(name, now)
        if uptime >= _LIVE_FLAP_STARTUP_SECONDS:
            return

        state = self._live_flap.setdefault(ident, {"failures": 0, "retry_at": 0.0})
        failures = int(state["failures"]) + 1
        delay = _LIVE_FLAP_DELAYS[min(failures - 1, len(_LIVE_FLAP_DELAYS) - 1)]
        state["failures"] = failures
        state["retry_at"] = now + delay
        self._log(
            "WARNING",
            f"feeder {ident}: {self._feeder_error_category(name, self.last_exit.get(name))}; "
            f"live retry in {delay:.0f}s",
        )

    def _reset_program_watchdog_grace(self, ident: str) -> None:
        now = time.monotonic()
        self._program_watchdog[ident] = {
            "grace_until": now + _PROGRAM_WATCHDOG_GRACE_SECONDS,
            "bad_since": None,
            "last_bytes": None,
            "last_growth": now,
        }

    def _watch_program(self, ident: str, data: dict[str, Any] | None) -> None:
        name = f"program:{ident}"
        if not self._alive(name):
            return

        now = time.monotonic()
        started = self.started_at.get(name, now)
        state = self._program_watchdog.setdefault(
            ident,
            {
                "grace_until": started + _PROGRAM_WATCHDOG_GRACE_SECONDS,
                "bad_since": None,
                "last_bytes": None,
                "last_growth": now,
            },
        )

        if now < float(state["grace_until"]):
            return

        received = self._bytes(data or {}, "bytesReceived", "inboundBytes")
        if not self._online(data):
            bad_since = state["bad_since"]
            if bad_since is None:
                state["bad_since"] = now
            elif now - float(bad_since) >= _PROGRAM_WATCHDOG_TIMEOUT:
                self._log("WARNING", f"program watchdog restarting {name}: output offline")
                self._terminate(name)
            return

        if received is None:
            return

        previous = state["last_bytes"]
        if previous is None or received > previous:
            state["last_bytes"] = received
            state["last_growth"] = now
            state["bad_since"] = None
            return

        if now - float(state["last_growth"]) >= _PROGRAM_WATCHDOG_TIMEOUT:
            self._log("WARNING", f"program watchdog restarting {name}: bytes stalled")
            self._terminate(name)

    def _ensure_program(self, ident: str, profile: str) -> None:
        name = f"program:{ident}"
        # Live still re-encodes OBS. Fallback is one encode in the feeder,
        # then a copy, so the slate does not wait on a second x264.
        argv = program_argv(
            self.config,
            ident,
            profile,
            copy=self.mode.get(ident, "fallback") != "live",
        )
        if self._alive(name) and self._launched_argv.get(name) != argv:
            self._terminate(name)
            self.backoff[name] = (0.0, _BACKOFF_MIN)
        self._ensure(name, argv)

    def _ensure(self, name: str, argv: list[str]) -> None:
        if name in self.manual_stopped:
            return

        now = time.monotonic()
        if self._alive(name):
            started = self.started_at.get(name, now)
            next_allowed, delay = self.backoff.get(name, (0.0, _BACKOFF_MIN))
            if now - started >= _BACKOFF_RESET_SECONDS and (
                next_allowed or delay != _BACKOFF_MIN
            ):
                self.backoff[name] = (0.0, _BACKOFF_MIN)
            return

        self._record_dead_process(name)
        next_allowed, delay = self.backoff.get(name, (0.0, _BACKOFF_MIN))
        if now < next_allowed:
            return

        self._start(name, argv)
        self.restarts[name] = self.restarts.get(name, 0) + 1
        self.backoff[name] = (now + delay, min(delay * 2, _BACKOFF_MAX))

    def _feeder_restart_allowed(self, name: str) -> bool:
        now = time.monotonic()

        if name not in self._dead_feeders:
            self._dead_feeders.add(name)
            started = self.started_at.get(name)

            if started is None or now - started >= _BACKOFF_RESET_SECONDS:
                self.backoff[name] = (0.0, _BACKOFF_MIN)
            else:
                _, delay = self.backoff.get(name, (0.0, _BACKOFF_MIN))
                self.backoff[name] = (
                    now + delay,
                    min(delay * 2, _BACKOFF_MAX),
                )

        return now >= self.backoff.get(name, (0.0, _BACKOFF_MIN))[0]

    def _ensure_feeder(
        self,
        item: dict[str, Any],
        wanted: str,
        *,
        death_forced_fallback: bool = False,
    ) -> None:
        ident = item["id"]
        name = f"feeder:{ident}"

        if name in self.manual_stopped:
            return

        if self._alive(name):
            started = self.started_at.get(name, time.monotonic())
            if time.monotonic() - started >= _BACKOFF_RESET_SECONDS:
                self.backoff[name] = (0.0, _BACKOFF_MIN)

            if self.mode.get(ident) != wanted:
                self._replace_feeder(item, wanted)
            return

        self._record_dead_process(name)

        mode_changed_by_detection = (
            self.mode.get(ident) != wanted and not death_forced_fallback
        )
        if mode_changed_by_detection:
            self.backoff[name] = (0.0, _BACKOFF_MIN)
            self._dead_feeders.add(name)
            self._replace_feeder(item, wanted)
            return

        if self._feeder_restart_allowed(name):
            self._replace_feeder(item, wanted)

    def _replace_feeder(self, item: dict[str, Any], wanted: str) -> None:
        ident = item["id"]
        name = f"feeder:{ident}"
        self._terminate(name)

        argv = (
            feeder_live_argv(self.config, ident)
            if wanted == "live"
            else feeder_fallback_argv(self.config, ident, item["profile"])
        )
        self._start(name, argv)
        self.restarts[name] = self.restarts.get(name, 0) + 1

        previous = self.mode.get(ident)
        self.mode[ident] = wanted
        if previous != wanted:
            self.mode_since[ident] = int(time.time())
            self.switches[ident] = self.switches.get(ident, 0) + (1 if previous else 0)
            self._log("INFO", f"input {ident} switched to {wanted}")

    def _render_mediamtx(self) -> Path:
        state_dir = Path(self.config.paths["state_dir"])
        state_dir.mkdir(parents=True, exist_ok=True)
        target = state_dir / "mediamtx.yml"
        temporary = state_dir / "mediamtx.yml.tmp"
        temporary.write_text(
            render_mediamtx(self.config, resolve_env=True),
            encoding="utf-8",
        )
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass
        temporary.replace(target)
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
        return target

    def _process_control(self) -> None:
        while True:
            try:
                action, target = self._control_queue.get_nowait()
            except queue.Empty:
                return

            if action == "reload":
                self._reload()
                continue

            names = self._target_names(target)
            if action == "stop":
                for name in names:
                    self.manual_stopped.add(name)
                    self._terminate(name)
            elif action == "start":
                for name in names:
                    self.manual_stopped.discard(name)
                    self.backoff[name] = (0.0, _BACKOFF_MIN)
                    if name.startswith("feeder:"):
                        self._dead_feeders.add(name)
            elif action == "restart":
                for name in names:
                    self.manual_stopped.discard(name)
                    self._terminate(name)
                    self.backoff[name] = (0.0, _BACKOFF_MIN)
                    if name.startswith("feeder:"):
                        self._dead_feeders.add(name)

    def _target_names(self, target: str) -> list[str]:
        if target == "all":
            names = ["mediamtx"]
            for item in self.config.inputs:
                ident = item["id"]
                names += [f"feeder:{ident}", f"program:{ident}"]
            names += [
                f"output:{input_id}:{output_id}"
                for input_id, output_id in self._route_pairs()
            ]
            return names

        if target == "mediamtx":
            return ["mediamtx"]

        if target.startswith("input:"):
            ident = target.split(":", 1)[1]
            names = [f"feeder:{ident}", f"program:{ident}"]
            names += [
                f"output:{input_id}:{output_id}"
                for input_id, output_id in self._route_pairs()
                if input_id == ident
            ]
            return names

        if target.startswith("output:"):
            return [target]

        return []

    def control(self, action: str, target: str) -> tuple[bool, str]:
        if action not in {"start", "stop", "restart", "reload"}:
            return False, "unknown action"
        if action == "reload":
            if target not in {"all", "mediamtx"}:
                return False, "reload target must be all"
        elif not self._target_names(target):
            return False, "unknown target"

        self._control_queue.put((action, target))
        return True, "queued"

    def _reload(self) -> None:
        try:
            updated = load_config(self.config.config_path, self.env_file)
        except Exception as exc:
            self._log("ERROR", f"reload rejected: {exc}")
            return

        old_config = self.config
        old_inputs = {item["id"]: item for item in old_config.inputs}
        old_outputs = {item["id"]: item for item in old_config.outputs}
        new_inputs = {item["id"]: item for item in updated.inputs}
        new_outputs = {item["id"]: item for item in updated.outputs}
        old_pairs = self._route_pairs()

        self.config = updated
        new_pairs = self._route_pairs()

        for ident in set(old_inputs) - set(new_inputs):
            for name in (f"feeder:{ident}", f"program:{ident}"):
                self._terminate(name)
                self.manual_stopped.discard(name)
                self._dead_feeders.discard(name)
            relay = self.relays.pop(ident, None)
            if relay is not None:
                relay.stop()
            self.mode.pop(ident, None)

        for pair in old_pairs - new_pairs:
            self._terminate(f"output:{pair[0]}:{pair[1]}")

        for ident in set(old_inputs) & set(new_inputs):
            if old_inputs[ident] != new_inputs[ident]:
                feeder_name = f"feeder:{ident}"
                self._terminate(feeder_name)
                self.backoff[feeder_name] = (0.0, _BACKOFF_MIN)
                self._dead_feeders.add(feeder_name)
                self._terminate(f"program:{ident}")

        for input_id, output_id in old_pairs & new_pairs:
            if old_outputs.get(output_id) != new_outputs.get(output_id):
                self._terminate(f"output:{input_id}:{output_id}")

        self._render_mediamtx()
        self._terminate("mediamtx")

        for warning in config_warnings(self.config):
            self._log("WARNING", warning)
        self._log("INFO", "configuration reloaded")

    def _progress(self, name: str) -> dict[str, float | None]:
        try:
            return parse_progress(
                progress_path(self.config, name).read_text(
                    encoding="utf-8",
                    errors="replace",
                )
            )
        except OSError:
            return {"fps": None, "kbps": None, "out_time_s": None}

    def _proc_snapshot(self, name: str) -> dict[str, Any]:
        process = self.children.get(name)
        alive = self._alive(name)
        now = time.monotonic()
        if alive:
            state = "running"
        elif name in self.manual_stopped:
            state = "stopped"
        elif self.backoff.get(name, (0.0, 0.0))[0] > now:
            state = "backoff"
        else:
            state = "waiting"

        uptime_s = None
        if alive and name in self.started_at:
            uptime_s = round(now - self.started_at[name], 1)

        return {
            "name": name,
            "pid": process.pid if alive and process is not None else None,
            "state": state,
            "uptime_s": uptime_s,
            "restarts": self.restarts.get(name, 0),
            "last_exit": self.last_exit.get(name),
            "last_error": self.last_error.get(name),
        }

    def status_snapshot(self) -> dict[str, Any]:
        outputs = self._output_items()
        input_details: list[dict[str, Any]] = []
        output_details: list[dict[str, Any]] = []

        for item in self.config.inputs:
            ident = item["id"]
            data = self._path_cache.get(f"in/{ident}")
            in_kbps, out_kbps = self._update_path_stats(f"in/{ident}", data)
            input_details.append(
                {
                    "id": ident,
                    "profile": item["profile"],
                    "mode": self.mode.get(ident, "fallback"),
                    "mode_since": self.mode_since.get(ident, self.started_wallclock),
                    "switches": self.switches.get(ident, 0),
                    "online": self._online(data),
                    "in_kbps": in_kbps,
                    "out_kbps": out_kbps,
                    "feeder": self._proc_snapshot(f"feeder:{ident}"),
                    "program": self._proc_snapshot(f"program:{ident}"),
                }
            )

        for route in self.config.routes:
            for output_id in route["outputs"]:
                output = outputs[output_id]
                name = f"output:{route['input']}:{output_id}"
                progress = self._progress(name)
                url = self._output_url(output)
                proc = self._proc_snapshot(name)

                if not output["enabled"]:
                    state = "disabled"
                elif not url:
                    state = "no-url"
                elif name in self.manual_stopped:
                    state = "stopped"
                elif proc["state"] == "running":
                    state = "running"
                elif not self._online(self._path_cache.get(f"out/{route['input']}")):
                    state = "waiting"
                else:
                    state = proc["state"]

                output_details.append(
                    {
                        "name": name,
                        "input": route["input"],
                        "id": output_id,
                        "enabled": output["enabled"],
                        "state": state,
                        "url": "<stream-url>" if url else "",
                        "kbps": progress["kbps"],
                        "fps": progress["fps"],
                        **proc,
                    }
                )

        return {
            "updated_at": int(time.time()),
            "started_at": self.started_wallclock,
            "config_path": self.config.config_path,
            "inputs": {
                item["id"]: self.mode.get(item["id"], "fallback")
                for item in self.config.inputs
            },
            "processes": {
                name: process.pid
                for name, process in self.children.items()
                if process.poll() is None
            },
            "input_details": input_details,
            "output_details": output_details,
            "routes": self.config.routes,
            "mediamtx": self._proc_snapshot("mediamtx"),
            "diagnosis": self._diagnosis(input_details, output_details),
        }

    def _read_tail(self, path: Path, limit: int = 80000) -> str:
        try:
            data = path.read_bytes()
        except OSError:
            return ""
        return data[-limit:].decode("utf-8", "replace")

    @staticmethod
    def _line_epoch(line: str) -> int | None:
        head = line[:19]
        for fmt in ("%Y/%m/%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                return int(time.mktime(time.strptime(head, fmt)))
            except ValueError:
                continue
        return None

    def _diagnosis(
        self,
        input_details: list[dict[str, Any]],
        output_details: list[dict[str, Any]],
    ) -> dict[str, Any]:
        log_dir = Path(self.config.paths["log_dir"])
        mediamtx_tail = self._read_tail(log_dir / "mediamtx.log")
        supervisor_tail = self._read_tail(log_dir / "supervisor.log")
        events: list[str] = []
        for line in (supervisor_tail + "\n" + mediamtx_tail).splitlines():
            lowered = line.lower()
            if "pass=" in lowered or "user=" in lowered or "rtmp://" in lowered:
                continue
            if not any(
                marker in line
                for marker in (
                    "reordered frames",
                    "bytes stalled",
                    "switched to",
                    "reader is too slow",
                    "stream unpublished",
                )
            ):
                continue
            happened = self._line_epoch(line)
            if happened is not None and happened < self.started_wallclock:
                continue
            events.append(line.strip()[-180:])
        reorder = sum("reordered frames" in line for line in events)
        stalled = sum("bytes stalled" in line for line in events)

        summary: list[str] = []
        for item in input_details:
            rate = item.get("in_kbps")
            rate_text = f"{rate} кбит/с" if isinstance(rate, (int, float)) else "скорость ещё считается"
            if item.get("mode") == "live" and item.get("online"):
                summary.append(f"Эфир с OBS идёт, вход online, {rate_text}.")
            elif item.get("mode") == "fallback":
                summary.append(
                    "Сейчас заставка. OBS не online уже несколько секунд, зрители видят ёжика, звук на заставке — тишина."
                )
            else:
                summary.append("Вход не в эфире.")
            feeder = item.get("feeder") or {}
            program = item.get("program") or {}
            feeder_restarts = int(feeder.get("restarts") or 0)
            program_restarts = int(program.get("restarts") or 0)
            if feeder_restarts >= 3:
                summary.append(
                    f"Читатель входа перезапускался {feeder_restarts} раз с этого запуска. "
                    "Каждый обрыв даёт щелчок. Это MediaMTX закрывает чтение из-за кадров H264 не по порядку, не провайдер."
                )
            if program_restarts >= 2:
                summary.append(
                    f"Кодировщик выхода перезапускался {program_restarts} раз. "
                    "На таком перезапуске звук пропадает целиком, пока процесс не поднимется."
                )
        running = [item for item in output_details if item.get("state") == "running"]
        quiet = [
            item
            for item in output_details
            if item.get("enabled") and item.get("state") != "running"
        ]
        if running:
            parts = []
            for item in running:
                kbps = item.get("kbps")
                label = str(item.get("id") or "выход")
                if isinstance(kbps, (int, float)):
                    label += f" {round(kbps)} кбит/с"
                parts.append(label)
            summary.append("Площадки принимают поток: " + ", ".join(parts) + ".")
        if quiet:
            summary.append(
                "Не принимают: "
                + ", ".join(
                    f"{item.get('id')} ({item.get('state')})" for item in quiet
                )
                + "."
            )
        summary.append(
            f"С этого запуска обрывов читателя: {reorder}. "
            "Ноль — ровнее прошлого запуска. Каждый обрыв щёлкает и картинку, и звук."
        )
        summary.append(
            f"С этого запуска остановок выхода: {stalled}."
        )
        if not summary:
            summary.append("Данных для диагноза пока нет. Подождите пару секунд.")
        summary.append(
            "Звук на выход копируется с входа и второй раз не кодируется. Если в плеере тишина, обновите страницу просмотра."
        )
        return {
            "summary": summary,
            "reorder_in_tail": reorder,
            "stalled_in_tail": stalled,
            "events": events[-8:],
        }

    def _write_state(self) -> None:
        state_dir = Path(self.config.paths["state_dir"])
        state_dir.mkdir(parents=True, exist_ok=True)
        target = state_dir / "status.json"
        temporary = state_dir / "status.json.tmp"
        temporary.write_text(
            json.dumps(
                self.status_snapshot(),
                ensure_ascii=False,
                separators=(",", ":"),
            )
            + "\n",
            encoding="utf-8",
        )
        temporary.replace(target)

    def _tick(self) -> None:
        self._process_control()
        self._path_cache = {}

        mediamtx_yml = Path(self.config.paths["state_dir"]) / "mediamtx.yml"
        self._ensure(
            "mediamtx",
            [self.config.binaries["mediamtx"], str(mediamtx_yml)],
        )

        for item in self.config.inputs:
            ident = item["id"]
            self._ensure_relay(ident)

            input_data = self._path_data(f"in/{ident}")
            output_data = self._path_data(f"out/{ident}")
            self._path_cache[f"in/{ident}"] = input_data
            self._path_cache[f"out/{ident}"] = output_data

            program_name = f"program:{ident}"
            feeder_name = f"feeder:{ident}"

            if ident in self._relay_broken_program:
                self._relay_broken_program.discard(ident)
                self._terminate(program_name)

            wanted = self._wanted_mode(ident, input_data)
            death_forced_fallback = False
            publisher_up = bool(
                input_data and self._online(input_data) and self._has_video(input_data)
            )
            if self.mode.get(ident) == "live" and not self._alive(feeder_name):
                self._record_dead_process(feeder_name)
                if publisher_up:
                    wanted = "live"
                    self.backoff[feeder_name] = (0.0, _BACKOFF_MIN)
                    self._dead_feeders.add(feeder_name)
                else:
                    self._handle_live_feeder_death(ident, feeder_name)

            if (
                wanted == "live"
                and not publisher_up
                and not self._live_retry_allowed(ident)
            ):
                wanted = "fallback"

            self._ensure_feeder(
                item,
                wanted,
                death_forced_fallback=death_forced_fallback,
            )
            self._ensure_program(ident, item["profile"])

            if self.mode.get(ident) == "live" and self._alive(feeder_name):
                started = self.started_at.get(feeder_name, time.monotonic())
                if time.monotonic() - started >= _LIVE_FLAP_STABLE_SECONDS:
                    self._live_flap.pop(ident, None)

            self._watch_program(ident, output_data)

        outputs = self._output_items()
        for input_id, output_id in self._route_pairs():
            output = outputs[output_id]
            name = f"output:{input_id}:{output_id}"

            if not output["enabled"] or not self._output_url(output):
                if self._alive(name):
                    self._terminate(name)
                continue

            if not self._online(self._path_cache.get(f"out/{input_id}")):
                continue

            self._ensure(
                name,
                output_argv(
                    self.config,
                    input_id,
                    output,
                    self._output_url(output),
                ),
            )

        self._write_state()

    def plan(self, mask_secrets: bool = True) -> list[dict[str, Any]]:
        result = [
            {
                "name": "mediamtx",
                "argv": [self.config.binaries["mediamtx"], "<generated-mediamtx.yml>"],
            }
        ]

        outputs = self._output_items()
        for item in self.config.inputs:
            ident = item["id"]
            result.append(
                {
                    "name": f"program:{ident}",
                    "argv": program_argv(self.config, ident, item["profile"]),
                }
            )
            result.append(
                {
                    "name": f"feeder:{ident}",
                    "argv": feeder_fallback_argv(
                        self.config,
                        ident,
                        item["profile"],
                    ),
                }
            )

        for input_id, output_id in self._route_pairs():
            output = outputs[output_id]
            if not output["enabled"]:
                continue
            url = self._output_url(output) or "<unset>"
            argv = output_argv(self.config, input_id, output, url)
            result.append(
                {
                    "name": f"output:{input_id}:{output_id}",
                    "argv": masked_argv(argv) if mask_secrets else argv,
                }
            )

        return result

    def _start_panel(self) -> None:
        if not self.config.panel["enabled"]:
            return

        state_dir = Path(self.config.paths["state_dir"])
        state_dir.mkdir(parents=True, exist_ok=True)
        token = secrets.token_urlsafe(24)
        token_path = state_dir / "panel.token"
        token_path.write_text(token + "\n", encoding="utf-8")
        try:
            os.chmod(token_path, 0o600)
        except OSError:
            pass

        self._panel_token_path = token_path
        self._panel_server = start_panel(
            self,
            "127.0.0.1",
            self.config.panel["port"],
            token,
        )

    def run(self) -> int:
        log_dir = Path(self.config.paths["log_dir"])
        log_dir.mkdir(parents=True, exist_ok=True)
        self._supervisor_log = (log_dir / "supervisor.log").open("ab", buffering=0)

        for warning in config_warnings(self.config):
            self._log("WARNING", warning)

        self._ensure_progress_dir()
        self._render_mediamtx()

        def stop_handler(_signum: int, _frame: Any) -> None:
            self.stopping = True

        try:
            signal.signal(signal.SIGTERM, stop_handler)
            signal.signal(signal.SIGINT, stop_handler)
        except ValueError:
            pass

        try:
            self._start_panel()
            while not self.stopping:
                self._tick()
                time.sleep(2)
            return 0
        finally:
            self.stopping = True
            for name in list(self.children):
                self._terminate(name)
            for relay in list(self.relays.values()):
                relay.stop()
            try:
                self._write_state()
            except OSError:
                pass
            stop_panel(self._panel_server)
            self._panel_server = None
            if self._supervisor_log is not None:
                self._supervisor_log.close()
                self._supervisor_log = None
