"""Command line interface for restream_router."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .config import ConfigError, config_warnings, load_config
from .mediamtx import render_mediamtx
from .supervisor import RouterSupervisor

__version__ = "1.1.0"


def _print_status(config) -> int:
    path = Path(config.paths["state_dir"]) / "status.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        print(f"status unavailable: {exc}", file=sys.stderr)
        return 1
    except json.JSONDecodeError as exc:
        print(f"invalid status.json: {exc}", file=sys.stderr)
        return 1

    print(f"updated_at={data.get('updated_at', '-')}")
    print("INPUTS")
    for item in data.get("input_details", []):
        print(
            f"{item.get('id', '-'):20} "
            f"{item.get('mode', '-'):10} "
            f"online={item.get('online', False)!s:5} "
            f"in={item.get('in_kbps', '-')!s}kbps "
            f"out={item.get('out_kbps', '-')!s}kbps"
        )

    print("OUTPUTS")
    for item in data.get("output_details", []):
        print(
            f"{item.get('name', '-'):36} "
            f"{item.get('state', '-'):10} "
            f"fps={item.get('fps', '-')!s} "
            f"kbps={item.get('kbps', '-')!s}"
        )
    return 0


def _control(config, action: str, target: str) -> int:
    state_dir = Path(config.paths["state_dir"])
    token_path = state_dir / "panel.token"
    try:
        token = token_path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        print(f"cannot read panel token: {exc}", file=sys.stderr)
        return 1

    port = config.panel["port"]
    payload = json.dumps({"action": action, "target": target}).encode("utf-8")
    request = Request(
        f"http://127.0.0.1:{port}/api/control",
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Content-Length": str(len(payload)),
            "X-Panel-Token": token,
            "Host": f"127.0.0.1:{port}",
        },
    )

    try:
        with urlopen(request, timeout=3) as response:
            result = json.load(response)
    except (HTTPError, URLError, OSError, json.JSONDecodeError) as exc:
        print(f"control failed: {exc}", file=sys.stderr)
        return 1

    print(str(result.get("message", "")))
    return 0 if result.get("ok") else 1


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m restream_router")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument(
        "command",
        choices=(
            "run",
            "check-config",
            "render-mediamtx",
            "print-plan",
            "status",
            "control",
        ),
    )
    parser.add_argument("--config", required=True)
    parser.add_argument("--env-file", default="/etc/restream-analog/secrets.env")
    parser.add_argument("action", nargs="?")
    parser.add_argument("target", nargs="?")
    args = parser.parse_args()

    try:
        config = load_config(args.config, args.env_file)

        if args.command == "check-config":
            print("config: OK")
            for warning in config_warnings(config):
                print(f"WARNING: {warning}", file=sys.stderr)
            return 0

        if args.command == "render-mediamtx":
            print(render_mediamtx(config), end="")
            return 0

        if args.command == "print-plan":
            print(
                json.dumps(
                    RouterSupervisor(config, env_file=args.env_file).plan(mask_secrets=True),
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0

        if args.command == "status":
            return _print_status(config)

        if args.command == "control":
            if not args.action or not args.target:
                parser.error("control requires ACTION TARGET")
            return _control(config, args.action, args.target)

        return RouterSupervisor(config, env_file=args.env_file).run()

    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
