import math
import re
from pathlib import Path
from urllib.parse import urlsplit

from .config import RouterConfig

_PROGRESS_BITRATE = re.compile(r"^(\d+(?:\.\d+)?)kbits/s$")
_LOCAL_STREAM_SCHEMES = {"rtmp", "srt", "udp", "tcp", "http"}
_LOCAL_STREAM_HOSTS = {"127.0.0.1", "::1", "localhost"}


def input_url(config: RouterConfig, ident: str) -> str:
    return f"rtmp://127.0.0.1:{config.network['rtmp_port']}/in/{ident}"


def input_read_url(config: RouterConfig, ident: str) -> str:
    # Local RTSP skips MediaMTX's RTMP H264 DTS extractor, which closes the
    # reader on "too many reordered frames". Publishing stays RTMP.
    return f"rtsp://127.0.0.1:{config.network['rtsp_port']}/in/{ident}"


def out_url(config: RouterConfig, ident: str) -> str:
    return f"rtmp://127.0.0.1:{config.network['rtmp_port']}/out/{ident}"


def progress_path(config: RouterConfig, name: str) -> Path:
    return Path(config.paths["state_dir"]) / "progress" / f"{name.replace(':', '--')}.txt"


def _progress_args(config: RouterConfig, name: str) -> list[str]:
    return [
        "-progress",
        str(progress_path(config, name)),
        "-stats_period",
        "2",
    ]


def profile_size(profile: str) -> tuple[int, int]:
    return (1920, 1080) if profile == "horizontal" else (1080, 1920)


def _video_filter(width: int, height: int, fps: int) -> str:
    return (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
        f"setsar=1,fps={fps}"
    )


def _audio_filter() -> str:
    return "aresample=48000:async=1,aformat=sample_rates=48000:channel_layouts=stereo"


def _file_audio_filter() -> str:
    # A finished file already has a steady clock. async stretches it and
    # makes the slate music sound like a second encode.
    return "aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo"


def _double_bitrate(bitrate: str) -> str:
    suffix = bitrate[-1]
    return f"{int(bitrate[:-1]) * 2}{suffix}"


def _mpegts_output_args(
    config: RouterConfig,
    *,
    live: bool = False,
) -> list[str]:
    fps = config.raw["video"]["fps"]
    bitrate = config.raw["video"]["bitrate"]

    video_args = [
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-tune",
        "zerolatency",
        "-profile:v",
        "high",
        "-pix_fmt",
        "yuv420p",
        "-b:v",
        bitrate,
        "-maxrate",
        bitrate,
    ]

    if live:
        video_args += [
            "-bufsize",
            _double_bitrate(bitrate),
        ]

    return [
        *video_args,
        "-g",
        str(fps),
        "-keyint_min",
        str(fps),
        "-bf",
        "0",
        "-sc_threshold",
        "0",
        "-x264-params",
        (
            f"keyint={fps}:min-keyint={fps}:scenecut=0:bframes=0:"
            "open-gop=0:repeat-headers=1"
        ),
        "-c:a",
        "aac",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-b:a",
        config.raw["video"]["audio_bitrate"],
        "-mpegts_flags",
        "+resend_headers",
        "-muxdelay",
        "0",
        "-flush_packets",
        "1",
        "-f",
        "mpegts",
        "pipe:1",
    ]


def feeder_live_argv(config: RouterConfig, ident: str) -> list[str]:
    input_item = next(item for item in config.inputs if item["id"] == ident)
    width, height = profile_size(input_item["profile"])
    fps = config.raw["video"]["fps"]

    return [
        config.binaries["ffmpeg"],
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "warning",
        *_progress_args(config, f"feeder:{ident}"),
        "-fflags",
        "+genpts+discardcorrupt+igndts",
        "-use_wallclock_as_timestamps",
        "1",
        "-rtsp_transport",
        "tcp",
        "-timeout",
        "5000000",
        "-i",
        input_read_url(config, ident),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-vf",
        _video_filter(width, height, fps),
        "-af",
        _audio_filter(),
        "-r",
        str(fps),
        "-fps_mode",
        "cfr",
        *_mpegts_output_args(config, live=True),
    ]


def feeder_fallback_argv(config: RouterConfig, ident: str, profile: str) -> list[str]:
    width, height = profile_size(profile)
    fps = config.raw["video"]["fps"]
    fallback = config.raw["fallback"]
    video_path = fallback.get("video")
    image = fallback.get("image")
    audio_path = fallback.get("audio")

    if video_path and Path(video_path).is_file():
        video = ["-re", "-stream_loop", "-1", "-i", video_path]
    elif image and Path(image).is_file():
        video = [
            "-re",
            "-loop",
            "1",
            "-framerate",
            str(fps),
            "-i",
            image,
        ]
    else:
        video = [
            "-re",
            "-f",
            "lavfi",
            "-i",
            f"color=c={fallback['color']}:s={width}x{height}:r={fps}",
        ]

    if audio_path and Path(audio_path).is_file():
        audio = ["-re", "-stream_loop", "-1", "-i", audio_path]
        audio_map = "1:a:0"
    elif video_path and Path(video_path).is_file():
        audio = []
        audio_map = "0:a:0?"
    else:
        audio = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        audio_map = "1:a:0"

    return [
        config.binaries["ffmpeg"],
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "warning",
        *_progress_args(config, f"fallback:{ident}"),
        *video,
        *audio,
        "-map",
        "0:v:0",
        "-map",
        audio_map,
        "-vf",
        _video_filter(width, height, fps),
        "-af",
        _file_audio_filter(),
        "-r",
        str(fps),
        "-fps_mode",
        "cfr",
        *_mpegts_output_args(config, live=True),
    ]


def program_argv(
    config: RouterConfig,
    ident: str,
    profile: str,
    *,
    copy: bool = False,
) -> list[str]:
    if copy:
        # Fallback is already one clean encode. Copy it; a second encode
        # stalls the local pipe and floods the decoder log.
        return [
            config.binaries["ffmpeg"],
            "-hide_banner",
            "-nostdin",
            "-loglevel",
            "warning",
            *_progress_args(config, f"program:{ident}"),
            "-fflags",
            "+genpts+discardcorrupt",
            "-f",
            "mpegts",
            "-i",
            "pipe:0",
            "-map",
            "0:v:0",
            "-map",
            "0:a:0?",
            "-c",
            "copy",
            "-flush_packets",
            "1",
            "-flvflags",
            "no_duration_filesize",
            "-f",
            "flv",
            out_url(config, ident),
        ]

    width, height = profile_size(profile)
    fps = config.raw["video"]["fps"]
    bitrate = config.raw["video"]["bitrate"]
    bufsize = _double_bitrate(bitrate)

    return [
        config.binaries["ffmpeg"],
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "warning",
        *_progress_args(config, f"program:{ident}"),
        "-fflags",
        "+genpts+discardcorrupt",
        "-err_detect",
        "ignore_err",
        "-reinit_filter",
        "0",
        "-f",
        "mpegts",
        "-i",
        "pipe:0",
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-vf",
        (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
            f"setsar=1,fps={fps},setpts=PTS"
        ),
        "-r",
        str(fps),
        "-fps_mode",
        "cfr",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-tune",
        "zerolatency",
        "-profile:v",
        "high",
        "-pix_fmt",
        "yuv420p",
        "-b:v",
        bitrate,
        "-minrate",
        bitrate,
        "-maxrate",
        bitrate,
        "-bufsize",
        bufsize,
        "-g",
        str(fps * 2),
        "-keyint_min",
        str(fps * 2),
        "-bf",
        "0",
        "-sc_threshold",
        "0",
        "-x264-params",
        "nal-hrd=cbr:force-cfr=1:bframes=0",
        "-c:a",
        "copy",
        "-max_muxing_queue_size",
        "4096",
        "-flush_packets",
        "1",
        "-flvflags",
        "no_duration_filesize",
        "-f",
        "flv",
        out_url(config, ident),
    ]


def output_argv(config: RouterConfig, input_id: str, output: dict, url: str) -> list[str]:
    return [
        config.binaries["ffmpeg"],
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "warning",
        *_progress_args(config, f"output:{input_id}:{output['id']}"),
        "-rw_timeout",
        "10000000",
        "-fflags",
        "+genpts+discardcorrupt",
        "-i",
        out_url(config, input_id),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-c",
        "copy",
        "-flush_packets",
        "1",
        "-flvflags",
        "no_duration_filesize",
        "-f",
        "flv",
        url,
    ]


def _finite_float(value: str) -> float | None:
    try:
        parsed = float(value)
    except ValueError:
        return None
    return parsed if math.isfinite(parsed) else None


def _out_time_seconds(block: dict[str, str]) -> float | None:
    for key in ("out_time_us", "out_time_ms"):
        value = block.get(key)
        if value is not None:
            parsed = _finite_float(value)
            if parsed is not None:
                return parsed / 1_000_000

    value = block.get("out_time")
    if not value:
        return None

    try:
        hours, minutes, seconds = value.split(":")
        return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    except (ValueError, TypeError):
        return None


def parse_progress(text: str) -> dict[str, float | None]:
    blocks: list[dict[str, str]] = []
    current: dict[str, str] = {}

    for line in text.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        current[key.strip()] = value.strip()
        if key.strip() == "progress":
            blocks.append(current)
            current = {}

    if current:
        blocks.append(current)

    block = blocks[-1] if blocks else {}
    fps = _finite_float(block["fps"]) if "fps" in block else None

    kbps = None
    bitrate = block.get("bitrate")
    if bitrate:
        match = _PROGRESS_BITRATE.fullmatch(bitrate)
        if match:
            kbps = _finite_float(match.group(1))

    return {
        "fps": fps,
        "kbps": kbps,
        "out_time_s": _out_time_seconds(block),
    }


def masked_argv(argv: list[str]) -> list[str]:
    masked: list[str] = []

    for value in argv:
        if value.startswith("pipe:"):
            masked.append(value)
            continue

        try:
            parsed = urlsplit(value)
        except ValueError:
            masked.append("<stream-url>")
            continue

        if not parsed.scheme or not parsed.netloc:
            masked.append(value)
            continue

        if (
            parsed.scheme in _LOCAL_STREAM_SCHEMES
            and parsed.hostname in _LOCAL_STREAM_HOSTS
        ):
            masked.append(value)
        else:
            masked.append("<stream-url>")

    return masked
