"""Local HTTP status and control panel for restream_router.

The panel intentionally uses only Python's standard library and is bound to
127.0.0.1. It is not intended to be exposed through a reverse proxy.
"""

from __future__ import annotations

import hmac
import html
import ipaddress
import json
import logging
import re
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlsplit, urlunsplit

_LOG = logging.getLogger(__name__)
_MAX_BODY = 4096

_URL_RE = re.compile(
    r"(?P<url>(?:rtmp|rtmps|srt|http|https)://[^\s<>'\"()]+)",
    re.IGNORECASE,
)
_CONTENT_LENGTH_RE = re.compile(r"^[0-9]+$")
_SECRET_QUERY_NAMES = {"pass", "key", "token", "passphrase", "streamid"}


_PAGE = """<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="panel-token" content="{token}">
<title>restream_router</title>
<style>
:root {{
  color-scheme:dark;
  --bg:#101319;
  --panel:#181d26;
  --line:#30394a;
  --text:#e7edf7;
  --muted:#9aa8bd;
  --green:#3bc47a;
  --red:#ed6262;
  --amber:#e2b657;
}}
* {{ box-sizing:border-box; }}
body {{
  margin:0;
  background:var(--bg);
  color:var(--text);
  font:14px/1.4 system-ui,-apple-system,"Segoe UI",sans-serif;
}}
header {{
  display:flex;
  gap:12px;
  align-items:center;
  flex-wrap:wrap;
  padding:16px 22px;
  border-bottom:1px solid var(--line);
  background:#141923;
}}
h1 {{ margin:0; font-size:19px; }}
.meta {{ color:var(--muted); flex:1; min-width:220px; }}
#connection {{ color:var(--green); font-weight:600; }}
#connection.offline {{ color:var(--red); }}
button {{
  color:var(--text);
  background:#202735;
  border:1px solid var(--line);
  border-radius:6px;
  padding:6px 9px;
  cursor:pointer;
}}
main {{ padding:18px 22px 34px; }}
section {{
  margin:0 0 22px;
  overflow:auto;
  background:var(--panel);
  border:1px solid var(--line);
  border-radius:9px;
}}
h2 {{
  margin:0;
  padding:11px 13px;
  font-size:15px;
  border-bottom:1px solid var(--line);
}}
pre {{
  margin:0;
  padding:13px;
  white-space:pre-wrap;
  word-break:break-word;
}}
#diagnosis {{
  border-color:#6d5830;
}}
#diagnosis h2 {{
  color:var(--amber);
}}
#diagnosis pre {{
  font-size:15px;
  line-height:1.45;
}}
.row {{
  display:flex;
  justify-content:space-between;
  gap:16px;
  padding:4px 0;
  border-bottom:1px solid var(--line);
}}
.row:last-child {{ border-bottom:0; }}
.ok {{ color:var(--green); }}
.bad {{ color:var(--red); }}
</style>
</head>
<body>
<header>
  <h1>restream_router</h1>
  <div class="meta">
    <div id="router-uptime">Аптайм: —</div>
    <div id="config-path">Конфиг: —</div>
  </div>
  <div id="connection">● связь с роутером</div>
  <button onclick="control('reload', 'all')">Перечитать конфиг</button>
  <button onclick="control('restart', 'all')">Рестарт всего</button>
  <button onclick="control('stop', 'all')">Стоп всего</button>
  <button onclick="control('start', 'all')">Старт всего</button>
</header>
<main>
<section id="diagnosis">
<h2>Что происходит</h2>
<pre id="diagnosis-text">Жду данные роутера…</pre>
</section>
<section>
<h2>Входы</h2>
<pre id="input-table">Нет данных</pre>
</section>
<section>
<h2>Выходы</h2>
<pre id="output-table">Нет данных</pre>
</section>
<section>
<h2>Матрица маршрутов</h2>
<pre id="route-matrix">Нет маршрутов</pre>
</section>
<section>
<h2>MediaMTX</h2>
<pre id="mediamtx">—</pre>
</section>
</main>
<script>
"use strict";

const token = document.querySelector('meta[name="panel-token"]').content;

function duration(value) {{
  if (value == null || !isFinite(value)) return "—";
  value = Math.max(0, Math.floor(value));
  const hours = Math.floor(value / 3600);
  const minutes = Math.floor((value % 3600) / 60);
  const seconds = value % 60;
  return hours + "ч " + String(minutes).padStart(2, "0") +
    "м " + String(seconds).padStart(2, "0") + "с";
}}

function rate(value) {{
  return (value == null) ? "—" : Math.round(value) + " кбит/с";
}}

function modeName(mode) {{
  if (mode === "live") return "эфир";
  if (mode === "fallback") return "заставка";
  return mode || "неизвестно";
}}

function stateName(state) {{
  const names = {{
    running: "идёт",
    waiting: "ждёт поток",
    stopped: "остановлен",
    backoff: "пауза перед повтором",
    disabled: "выключен",
    "no-url": "нет адреса"
  }};
  return names[state] || state || "—";
}}

function update(data) {{
  const now = Math.floor(Date.now() / 1000);
  const uptime = data.started_at ? now - data.started_at : null;
  document.getElementById("router-uptime").textContent =
    "Аптайм: " + duration(uptime);
  document.getElementById("config-path").textContent =
    "Конфиг: " + (data.config_path || "—");

  const diagnosis = data.diagnosis || {{}};
  const summary = diagnosis.summary || ["Диагноз ещё не посчитан."];
  const events = diagnosis.events || [];
  document.getElementById("diagnosis-text").textContent =
    summary.join("\\n\\n") +
    (events.length ? "\\n\\nПоследние события:\\n" + events.join("\\n") : "");

  document.getElementById("input-table").textContent =
    (data.input_details || []).map(function(item) {{
      const feeder = item.feeder || {{}};
      const program = item.program || {{}};
      return [
        item.id + ": " + modeName(item.mode) +
          (item.online ? ", OBS online" : ", OBS offline"),
        "вход " + rate(item.in_kbps) + ", переключений " + (item.switches || 0),
        "читатель " + stateName(feeder.state) +
          ", рестартов " + (feeder.restarts || 0) +
          ", живёт " + duration(feeder.uptime_s),
        "кодировщик " + stateName(program.state) +
          ", рестартов " + (program.restarts || 0) +
          ", живёт " + duration(program.uptime_s)
      ].join("\\n");
    }}).join("\\n\\n") || "Нет входов";

  document.getElementById("output-table").textContent =
    (data.output_details || []).map(function(item) {{
      return item.id + ": " + stateName(item.state) +
        ", " + rate(item.kbps) +
        ", " + (item.fps == null ? "—" : Math.round(item.fps) + " к/с") +
        ", рестартов " + (item.restarts || 0);
    }}).join("\\n") || "Нет выходов";

  document.getElementById("route-matrix").textContent =
    (data.routes || []).map(function(route) {{
      return route.input + " → " + (route.outputs || []).join(", ");
    }}).join("\\n") || "Нет маршрутов";

  const mtx = data.mediamtx || {{}};
  document.getElementById("mediamtx").textContent =
    "состояние: " + stateName(mtx.state) + "\\n" +
    "живёт: " + duration(mtx.uptime_s) + "\\n" +
    "рестартов: " + (mtx.restarts || 0) + "\\n" +
    "обрывов reorder в хвосте лога: " + (diagnosis.reorder_in_tail || 0) + "\\n" +
    "остановок program в хвосте лога: " + (diagnosis.stalled_in_tail || 0);
}}

async function poll() {{
  const indicator = document.getElementById("connection");
  try {{
    const response = await fetch("/api/status", {{
      cache:"no-store",
      credentials:"same-origin"
    }});
    if (!response.ok) throw new Error("HTTP " + response.status);
    update(await response.json());
    indicator.textContent = "● связь с роутером";
    indicator.classList.remove("offline");
  }} catch (_) {{
    indicator.textContent = "● нет связи с роутером";
    indicator.classList.add("offline");
  }}
}}

async function control(action, target) {{
  try {{
    const response = await fetch("/api/control", {{
      method:"POST",
      credentials:"same-origin",
      headers:{{
        "Content-Type":"application/json",
        "X-Panel-Token":token
      }},
      body:JSON.stringify({{action:action, target:target}})
    }});
    const result = await response.json();
    if (!result.ok) alert(result.message || "Команда отклонена");
    poll();
  }} catch (_) {{
    alert("Нет связи с роутером");
  }}
}}

poll();
setInterval(poll, 2000);
</script>
</body>
</html>
"""


def _is_loopback_host(host: str | None) -> bool:
    """Return whether a URL host is explicitly local to this machine."""
    if host is None:
        return False
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _sanitize_url(match: re.Match[str]) -> str:
    """Mask remote stream URLs and sensitive query values in local URLs."""
    value = match.group("url")
    parsed = urlsplit(value)

    if not _is_loopback_host(parsed.hostname):
        return "<stream-url>"

    if not parsed.query:
        return value

    query_items = parse_qsl(parsed.query, keep_blank_values=True)
    sanitized_query = [
        (name, "***" if name.lower() in _SECRET_QUERY_NAMES else item_value)
        for name, item_value in query_items
    ]
    return urlunsplit(
        (
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            parsed.query and urlencode(sanitized_query, doseq=True),
            parsed.fragment,
        )
    )


def sanitize_snapshot(obj: Any) -> Any:
    """Recursively remove stream URLs and stream credentials from a snapshot."""
    if isinstance(obj, str):
        return _URL_RE.sub(_sanitize_url, obj)
    if isinstance(obj, dict):
        return {
            sanitize_snapshot(key): sanitize_snapshot(value)
            for key, value in obj.items()
        }
    if isinstance(obj, list):
        return [sanitize_snapshot(item) for item in obj]
    if isinstance(obj, tuple):
        return tuple(sanitize_snapshot(item) for item in obj)
    if isinstance(obj, set):
        return {sanitize_snapshot(item) for item in obj}
    return obj


def _panel_logger(supervisor: Any) -> logging.Logger:
    logger = getattr(supervisor, "logger", None)
    if logger is not None and hasattr(logger, "debug"):
        return logger
    return _LOG


def start_panel(
    supervisor: Any,
    host: str,
    port: int,
    token: str,
) -> ThreadingHTTPServer:
    """Start the local panel in a daemon thread and return its HTTP server."""
    if host != "127.0.0.1":
        raise ValueError("panel host must be 127.0.0.1")

    panel_log = _panel_logger(supervisor)

    class PanelHandler(BaseHTTPRequestHandler):
        server_version = "restream_router_panel"
        sys_version = ""

        def log_message(self, format: str, *args: Any) -> None:
            panel_log.debug("panel http: " + format, *args)

        def _host_ok(self) -> bool:
            host_header = self.headers.get("Host", "")
            actual_port = int(self.server.server_address[1])
            return host_header in {
                f"127.0.0.1:{actual_port}",
                f"localhost:{actual_port}",
            }

        def _headers(self, content_type: str, length: int) -> None:
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self' 'unsafe-inline'",
            )

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self._headers(content_type, len(body))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(
                payload,
                ensure_ascii=False,
                separators=(",", ":"),
            ).encode("utf-8")
            self._send(status, body, "application/json; charset=utf-8")

        def _host_error(self) -> None:
            self._json(
                HTTPStatus.MISDIRECTED_REQUEST,
                {"ok": False, "message": "invalid Host header"},
            )

        def do_GET(self) -> None:
            if not self._host_ok():
                self._host_error()
                return

            path = urlparse(self.path).path
            if path == "/":
                escaped_token = html.escape(str(token), quote=True)
                body = _PAGE.format(token=escaped_token).encode("utf-8")
                self._send(HTTPStatus.OK, body, "text/html; charset=utf-8")
                return

            if path == "/api/status":
                try:
                    snapshot = supervisor.status_snapshot()
                    if not isinstance(snapshot, dict):
                        raise TypeError("status_snapshot returned non-dict")
                    snapshot = sanitize_snapshot(snapshot)
                except Exception:
                    panel_log.exception("panel status_snapshot failed")
                    self._json(
                        HTTPStatus.SERVICE_UNAVAILABLE,
                        {"ok": False, "message": "status unavailable"},
                    )
                    return
                self._json(HTTPStatus.OK, snapshot)
                return

            self._json(
                HTTPStatus.NOT_FOUND,
                {"ok": False, "message": "not found"},
            )

        def do_POST(self) -> None:
            if not self._host_ok():
                self._host_error()
                return

            if urlparse(self.path).path != "/api/control":
                self._json(
                    HTTPStatus.NOT_FOUND,
                    {"ok": False, "message": "not found"},
                )
                return

            if self.headers.get("Transfer-Encoding") is not None:
                self._json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "message": "Transfer-Encoding is not supported"},
                )
                return

            length_values = self.headers.get_all("Content-Length")
            if length_values is None:
                self._json(
                    HTTPStatus.LENGTH_REQUIRED,
                    {"ok": False, "message": "Content-Length required"},
                )
                return

            if (
                len(length_values) != 1
                or _CONTENT_LENGTH_RE.fullmatch(length_values[0]) is None
            ):
                self._json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "message": "invalid Content-Length"},
                )
                return

            length = int(length_values[0])

            if length > _MAX_BODY:
                self._json(
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                    {"ok": False, "message": "request body too large"},
                )
                return

            supplied_token = self.headers.get("X-Panel-Token", "")
            if not hmac.compare_digest(str(supplied_token), str(token)):
                self._json(
                    HTTPStatus.FORBIDDEN,
                    {"ok": False, "message": "forbidden"},
                )
                return

            body = self.rfile.read(length)
            if len(body) != length:
                self._json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "message": "incomplete request body"},
                )
                return

            try:
                payload = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "message": "invalid JSON"},
                )
                return

            if not isinstance(payload, dict):
                self._json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "message": "JSON object required"},
                )
                return

            action = payload.get("action")
            target = payload.get("target")
            if not isinstance(action, str) or not isinstance(target, str):
                self._json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "message": "action and target must be strings"},
                )
                return

            try:
                ok, message = supervisor.control(action, target)
            except Exception:
                panel_log.exception("panel control failed: %s %s", action, target)
                self._json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"ok": False, "message": "control unavailable"},
                )
                return

            self._json(
                HTTPStatus.OK,
                {
                    "ok": bool(ok),
                    "message": sanitize_snapshot(str(message)),
                },
            )

    server = ThreadingHTTPServer((host, int(port)), PanelHandler)
    server.daemon_threads = True
    thread = threading.Thread(
        target=server.serve_forever,
        name="restream-router-panel",
        daemon=True,
    )
    server.panel_thread = thread  # type: ignore[attr-defined]
    thread.start()
    return server


def stop_panel(server: ThreadingHTTPServer | None) -> None:
    """Stop a server returned by :func:`start_panel`."""
    if server is None:
        return
    server.shutdown()
    server.server_close()
    thread = getattr(server, "panel_thread", None)
    if isinstance(thread, threading.Thread) and thread is not threading.current_thread():
        thread.join(timeout=2.0)
