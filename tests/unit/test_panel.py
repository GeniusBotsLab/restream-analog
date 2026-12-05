import http.client
import json
import socket
from typing import Any

import pytest

from restream_router.panel import start_panel, stop_panel


class FakeSupervisor:
    def __init__(self) -> None:
        self.control_calls: list[tuple[str, str]] = []
        self.snapshot: dict[str, Any] = {
            "started_at": 1,
            "config_path": "routes.json",
            "input_details": [],
            "output_details": [],
            "routes": [],
            "mediamtx": {"state": "running"},
        }
        self.control_message = "accepted"

    def status_snapshot(self) -> dict[str, Any]:
        return self.snapshot

    def control(self, action: str, target: str) -> tuple[bool, str]:
        self.control_calls.append((action, target))
        return True, self.control_message


@pytest.fixture
def panel() -> tuple[FakeSupervisor, Any, str]:
    supervisor = FakeSupervisor()
    token = "${PANEL_TOKEN}"
    server = start_panel(supervisor, "127.0.0.1", 0, token)
    try:
        yield supervisor, server, token
    finally:
        stop_panel(server)


def request(
    server: Any,
    method: str,
    path: str,
    *,
    host: str | None = None,
    headers: dict[str, str] | None = None,
    body: str | None = None,
) -> tuple[int, dict[str, str], bytes]:
    connection = http.client.HTTPConnection(
        "127.0.0.1",
        server.server_address[1],
        timeout=2,
    )
    request_headers = dict(headers or {})
    if host is not None:
        request_headers["Host"] = host

    connection.request(method, path, body=body, headers=request_headers)
    response = connection.getresponse()
    response_body = response.read()
    response_headers = dict(response.getheaders())
    status = response.status
    connection.close()
    return status, response_headers, response_body


def raw_request(server: Any, request_data: bytes) -> bytes:
    connection = socket.create_connection(
        ("127.0.0.1", server.server_address[1]),
        timeout=2,
    )
    try:
        connection.sendall(request_data)
        response = b""
        while True:
            chunk = connection.recv(4096)
            if not chunk:
                break
            response += chunk
        return response
    finally:
        connection.close()


def test_panel_serves_html_with_token_and_table_ids(
    panel: tuple[FakeSupervisor, Any, str],
) -> None:
    _, server, token = panel

    status, headers, body = request(server, "GET", "/")
    document = body.decode("utf-8")

    assert status == 200
    assert headers["Content-Type"].startswith("text/html")
    assert token in document
    assert 'id="input-table"' in document
    assert 'id="output-table"' in document
    assert 'id="route-matrix"' in document
    assert "${STREAM_KEY}" not in document


def test_panel_status_endpoint_returns_snapshot_json(
    panel: tuple[FakeSupervisor, Any, str],
) -> None:
    _, server, _ = panel

    status, headers, body = request(server, "GET", "/api/status")

    assert status == 200
    assert headers["Content-Type"].startswith("application/json")
    assert json.loads(body) == {
        "started_at": 1,
        "config_path": "routes.json",
        "input_details": [],
        "output_details": [],
        "routes": [],
        "mediamtx": {"state": "running"},
    }


def test_panel_masks_remote_stream_url_in_status_and_html(
    panel: tuple[FakeSupervisor, Any, str],
) -> None:
    supervisor, server, _ = panel
    stream_key = "${STREAM_KEY}"
    supervisor.snapshot["output_details"] = [
        {
            "id": "main",
            "last_error": f"publish failed: rtmp://live.example.com/app/{stream_key}",
        }
    ]

    status, _, status_body = request(server, "GET", "/api/status")
    html_status, _, html_body = request(server, "GET", "/")

    assert status == 200
    assert html_status == 200
    assert stream_key.encode() not in status_body
    assert b"<stream-url>" in status_body
    assert stream_key.encode("utf-8") not in html_body


def test_panel_control_requires_token(
    panel: tuple[FakeSupervisor, Any, str],
) -> None:
    supervisor, server, _ = panel
    body = json.dumps({"action": "restart", "target": "all"})

    status, _, response_body = request(
        server,
        "POST",
        "/api/control",
        headers={"Content-Type": "application/json"},
        body=body,
    )

    assert status == 403
    assert json.loads(response_body) == {"ok": False, "message": "forbidden"}
    assert supervisor.control_calls == []


def test_panel_control_with_token_calls_supervisor(
    panel: tuple[FakeSupervisor, Any, str],
) -> None:
    supervisor, server, token = panel
    body = json.dumps({"action": "restart", "target": "input:camera-main"})

    status, _, response_body = request(
        server,
        "POST",
        "/api/control",
        headers={
            "Content-Type": "application/json",
            "X-Panel-Token": token,
        },
        body=body,
    )

    assert status == 200
    assert json.loads(response_body) == {"ok": True, "message": "accepted"}
    assert supervisor.control_calls == [("restart", "input:camera-main")]


def test_panel_masks_remote_stream_url_in_control_message(
    panel: tuple[FakeSupervisor, Any, str],
) -> None:
    supervisor, server, token = panel
    stream_key = "${STREAM_KEY}"
    supervisor.control_message = (
        f"publish failed: rtmp://live.example.com/app/{stream_key}"
    )
    body = json.dumps({"action": "restart", "target": "all"})

    status, _, response_body = request(
        server,
        "POST",
        "/api/control",
        headers={
            "Content-Type": "application/json",
            "X-Panel-Token": token,
        },
        body=body,
    )

    response_payload = json.loads(response_body)

    assert status == 200
    assert stream_key not in response_payload["message"]
    assert "<stream-url>" in response_payload["message"]
    assert supervisor.control_calls == [("restart", "all")]


def test_panel_rejects_transfer_encoding(
    panel: tuple[FakeSupervisor, Any, str],
) -> None:
    supervisor, server, token = panel

    status, _, response_body = request(
        server,
        "POST",
        "/api/control",
        headers={
            "Content-Type": "application/json",
            "Transfer-Encoding": "chunked",
            "X-Panel-Token": token,
        },
        body=json.dumps({"action": "restart", "target": "all"}),
    )

    assert status == 400
    assert json.loads(response_body)["ok"] is False
    assert supervisor.control_calls == []


def test_panel_rejects_duplicate_content_length(
    panel: tuple[FakeSupervisor, Any, str],
) -> None:
    supervisor, server, token = panel
    port = server.server_address[1]
    response = raw_request(
        server,
        (
            "POST /api/control HTTP/1.1\r\n"
            f"Host: 127.0.0.1:{port}\r\n"
            f"X-Panel-Token: {token}\r\n"
            "Content-Type: application/json\r\n"
            "Content-Length: 0\r\n"
            "Content-Length: 0\r\n"
            "\r\n"
        ).encode(),
    )

    assert response.startswith(b"HTTP/1.0 400 ")
    assert supervisor.control_calls == []


def test_panel_rejects_untrusted_host(
    panel: tuple[FakeSupervisor, Any, str],
) -> None:
    _, server, _ = panel

    status, _, body = request(server, "GET", "/", host="evil.com")

    assert status in {403, 421}
    assert json.loads(body)["ok"] is False


def test_start_panel_rejects_non_localhost_binding() -> None:
    with pytest.raises(ValueError, match="127\\.0\\.0\\.1"):
        start_panel(FakeSupervisor(), "0.0.0.0", 0, "${PANEL_TOKEN}")
