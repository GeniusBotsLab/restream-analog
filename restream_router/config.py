import ipaddress
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_BITRATE = re.compile(r"^(\d+)(k|M)$")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class RouterConfig:
    raw: dict[str, Any]
    env: dict[str, str]
    config_path: str

    @property
    def paths(self) -> dict[str, str]:
        return self.raw["paths"]

    @property
    def binaries(self) -> dict[str, str]:
        return self.raw["binaries"]

    @property
    def network(self) -> dict[str, Any]:
        return self.raw["network"]

    @property
    def panel(self) -> dict[str, Any]:
        return self.raw["panel"]

    @property
    def limits(self) -> dict[str, Any]:
        return self.raw["limits"]

    @property
    def inputs(self) -> list[dict[str, Any]]:
        return self.raw["inputs"]

    @property
    def outputs(self) -> list[dict[str, Any]]:
        return self.raw["outputs"]

    @property
    def routes(self) -> list[dict[str, Any]]:
        return self.raw["routes"]


def read_env_file(path: str) -> dict[str, str]:
    result: dict[str, str] = {}
    file = Path(path)
    if not file.exists():
        return result

    for number, line in enumerate(file.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            raise ConfigError(f"{path}:{number}: expected NAME=value")

        name, value = line.split("=", 1)
        name, value = name.strip(), value.strip()
        if not _ENV_NAME.match(name):
            raise ConfigError(f"{path}:{number}: invalid environment variable name")

        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        result[name] = value

    return result


def _fail(message: str) -> None:
    raise ConfigError(message)


def _ids(items: list[dict[str, Any]], what: str) -> set[str]:
    found: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            _fail(f"{what}: each item must be an object")

        ident = item.get("id")
        if not isinstance(ident, str) or not _ID.match(ident):
            _fail(f"{what}: each id must match {_ID.pattern}")
        if ident in found:
            _fail(f"{what}: duplicate id {ident!r}")
        found.add(ident)
    return found


def _require_dict(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        _fail(f"{name} must be an object")
    return value


def _validate_port(value: Any, name: str, *, minimum: int = 1) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or not minimum <= value <= 65535:
        _fail(f"{name} must be an integer from {minimum} to 65535")


def _bitrate_kbps(value: Any, name: str, minimum: int, maximum: int) -> None:
    if not isinstance(value, str):
        _fail(f"{name} must match ^\\d+(k|M)$")

    match = _BITRATE.fullmatch(value)
    if not match:
        _fail(f"{name} must match ^\\d+(k|M)$")

    amount = int(match.group(1))
    kbps = amount * (1000 if match.group(2) == "M" else 1)
    if not minimum <= kbps <= maximum:
        _fail(
            f"{name} must be between "
            f"{minimum}k and {maximum // 1000}M"
            if maximum >= 1000
            else f"{name} must be between {minimum}k and {maximum}k"
        )


def _validate_allowlist(ident: str, allowlist: Any) -> None:
    if not isinstance(allowlist, list) or not allowlist:
        _fail(f"input {ident}: allowlist must be a non-empty list of IP/CIDR strings")

    for entry in allowlist:
        if not isinstance(entry, str) or not entry:
            _fail(f"input {ident}: allowlist must be a non-empty list of IP/CIDR strings")
        try:
            ipaddress.ip_network(entry, strict=False)
        except ValueError as exc:
            _fail(f"input {ident}: invalid allowlist CIDR {entry!r}: {exc}")


def validate_config(raw: Any) -> dict[str, Any]:
    raw = _require_dict(raw, "root")
    for key in ("inputs", "outputs", "routes"):
        if not isinstance(raw.get(key), list):
            _fail(f"{key} must be a list")

    raw.setdefault("paths", {})
    raw.setdefault("binaries", {})
    raw.setdefault("network", {})
    raw.setdefault("video", {})
    raw.setdefault("fallback", {})
    raw.setdefault("panel", {})
    raw.setdefault("limits", {})

    paths = _require_dict(raw["paths"], "paths")
    binaries = _require_dict(raw["binaries"], "binaries")
    network = _require_dict(raw["network"], "network")
    video = _require_dict(raw["video"], "video")
    fallback = _require_dict(raw["fallback"], "fallback")
    panel = _require_dict(raw["panel"], "panel")
    limits = _require_dict(raw["limits"], "limits")

    paths.setdefault("log_dir", "/var/log/restream-analog")
    paths.setdefault("state_dir", "/var/lib/restream-analog")

    binaries.setdefault("ffmpeg", "ffmpeg")
    binaries.setdefault("mediamtx", "mediamtx")

    network.setdefault("rtmp_bind", "0.0.0.0")
    network.setdefault("rtmp_port", 1935)
    network.setdefault("api_port", 9997)
    network.setdefault("srt_port", 8890)
    network.setdefault("rtsp_port", 8554)

    video.setdefault("fps", 30)
    video.setdefault("bitrate", "6000k")
    video.setdefault("audio_bitrate", "128k")

    fallback.setdefault("color", "black")
    fallback.setdefault("image", None)

    panel.setdefault("enabled", True)
    panel.setdefault("port", 8787)

    limits.setdefault("warn_processes", 64)

    if not isinstance(paths["log_dir"], str) or not paths["log_dir"]:
        _fail("paths.log_dir must be a non-empty string")
    if not isinstance(paths["state_dir"], str) or not paths["state_dir"]:
        _fail("paths.state_dir must be a non-empty string")
    if not isinstance(network["rtmp_bind"], str) or not network["rtmp_bind"]:
        _fail("network.rtmp_bind must be a non-empty string")

    _validate_port(network["rtmp_port"], "network.rtmp_port")
    _validate_port(network["api_port"], "network.api_port")
    _validate_port(network["srt_port"], "network.srt_port")
    _validate_port(network["rtsp_port"], "network.rtsp_port")
    _validate_port(panel["port"], "panel.port", minimum=1024)

    if not isinstance(panel["enabled"], bool):
        _fail("panel.enabled must be boolean")
    if (
        not isinstance(limits["warn_processes"], int)
        or isinstance(limits["warn_processes"], bool)
        or limits["warn_processes"] < 1
    ):
        _fail("limits.warn_processes must be a positive integer")

    if not isinstance(video["fps"], int) or isinstance(video["fps"], bool) or video["fps"] <= 0:
        _fail("video.fps must be a positive integer")
    _bitrate_kbps(video["bitrate"], "video.bitrate", 300, 50_000)
    _bitrate_kbps(video["audio_bitrate"], "video.audio_bitrate", 32, 512)

    if not isinstance(fallback["color"], str):
        _fail("fallback.color must be a string")
    if fallback["image"] is not None and not isinstance(fallback["image"], str):
        _fail("fallback.image must be a string or null")
    fallback.setdefault("video", None)
    if fallback["video"] is not None and not isinstance(fallback["video"], str):
        _fail("fallback.video must be a string or null")
    fallback.setdefault("audio", None)
    if fallback["audio"] is not None and not isinstance(fallback["audio"], str):
        _fail("fallback.audio must be a string or null")

    input_ids = _ids(raw["inputs"], "inputs")
    output_ids = _ids(raw["outputs"], "outputs")

    for item in raw["inputs"]:
        ident = item["id"]
        if item.get("profile") not in ("horizontal", "vertical"):
            _fail(f"input {ident}: profile must be horizontal or vertical")

        item.setdefault("allowlist", [])
        item.setdefault("auth", None)
        item.setdefault("srt", False)

        _validate_allowlist(ident, item["allowlist"])

        auth = item["auth"]
        if auth is not None:
            if not isinstance(auth, dict):
                _fail(f"input {ident}: auth must be an object")
            for key in ("user_env", "pass_env"):
                if key not in auth or not isinstance(auth[key], str) or not _ENV_NAME.match(auth[key]):
                    _fail(f"input {ident}: auth.{key} must be an environment variable name")

        if not isinstance(item["srt"], bool):
            _fail(f"input {ident}: srt must be boolean")

    for item in raw["outputs"]:
        ident = item["id"]
        item.setdefault("enabled", True)
        if not isinstance(item["enabled"], bool):
            _fail(f"output {ident}: enabled must be boolean")

        env_name = item.get("url_env")
        if not isinstance(env_name, str) or not _ENV_NAME.match(env_name):
            _fail(f"output {ident}: url_env must be an environment variable name")

    seen_pairs: set[tuple[str, str]] = set()
    for route in raw["routes"]:
        if not isinstance(route, dict) or not isinstance(route.get("input"), str):
            _fail("each route must contain input")
        if route["input"] not in input_ids:
            _fail(f"route references unknown input {route['input']!r}")

        outputs = route.get("outputs")
        if not isinstance(outputs, list) or not outputs:
            _fail(f"route {route['input']}: outputs must be a non-empty list")

        for output in outputs:
            if not isinstance(output, str) or output not in output_ids:
                _fail(f"route references unknown output {output!r}")
            pair = (route["input"], output)
            if pair in seen_pairs:
                _fail(f"duplicate route {pair[0]} -> {pair[1]}")
            seen_pairs.add(pair)

    return raw


def warnings(config: RouterConfig) -> list[str]:
    result: list[str] = []

    for item in config.inputs:
        if "0.0.0.0/0" in item["allowlist"] or "::/0" in item["allowlist"]:
            result.append(
                f"input {item['id']} allows all addresses; this is only safe when explicitly intended"
            )

    for output in config.outputs:
        if output["enabled"] and not config.env.get(output["url_env"], ""):
            result.append(
                f"enabled output {output['id']} has empty {output['url_env']}; it will be skipped by run"
            )

    route_pairs = sum(len(route["outputs"]) for route in config.routes)
    process_count = 1 + 2 * len(config.inputs) + route_pairs
    limit = config.limits["warn_processes"]
    if process_count > limit:
        result.append(
            f"configuration may start about {process_count} processes, "
            f"above limits.warn_processes={limit}"
        )

    return result


def config_warnings(config: RouterConfig) -> list[str]:
    """Backward-compatible name used by older CLI and supervisor code."""
    return warnings(config)


def load_config(config_path: str, env_file: str | None = None) -> RouterConfig:
    try:
        raw = json.loads(Path(config_path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"cannot read {config_path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{config_path}: invalid JSON: {exc}") from exc

    raw = validate_config(raw)

    env = dict(os.environ)
    if env_file is not None:
        env.update(read_env_file(env_file))

    return RouterConfig(raw=raw, env=env, config_path=config_path)
