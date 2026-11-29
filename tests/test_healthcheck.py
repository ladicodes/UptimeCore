import http.server
import socket
import threading
import time
import urllib.error
from unittest import mock

import pytest

from uptimecore import healthcheck
from uptimecore.healthcheck import check_http


class _Handler(http.server.BaseHTTPRequestHandler):
    status = 200
    body = b'{"status": "ok"}'

    def do_GET(self):
        self.send_response(self.status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(self.body)

    def log_message(self, *args):
        pass


@pytest.fixture
def http_server():
    servers = []

    def start(status=200, body=b'{"status": "ok"}'):
        handler = type("H", (_Handler,), {"status": status, "body": body})
        srv = http.server.HTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        servers.append(srv)
        return f"http://127.0.0.1:{srv.server_port}/health"

    yield start
    for srv in servers:
        srv.shutdown()
        srv.server_close()


def test_healthy_service_passes_and_reports_latency(http_server):
    result = check_http(http_server(), timeout=2)
    assert result.ok
    assert result.reason is None
    assert result.latency_ms is not None and result.latency_ms >= 0


def test_http_500_is_unhealthy(http_server):
    result = check_http(http_server(status=500, body=b"boom"), timeout=2)
    assert not result.ok
    assert result.reason == "HTTP 500"


def test_non_200_success_code_is_unhealthy(http_server):
    # urllib does not raise for 2xx codes other than 200; the check must.
    result = check_http(http_server(status=201), timeout=2)
    assert not result.ok
    assert result.reason == "HTTP 201"


def test_200_with_bad_status_is_unhealthy(http_server):
    result = check_http(http_server(body=b'{"status": "degraded"}'), timeout=2)
    assert not result.ok
    assert "degraded" in result.reason


def test_200_with_non_json_body_is_unhealthy(http_server):
    result = check_http(http_server(body=b"<html>ok</html>"), timeout=2)
    assert not result.ok
    assert result.reason == "invalid health response body"


def test_connection_refused_is_unhealthy():
    # Bind then close a socket to get a port with nothing listening on it.
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    result = check_http(f"http://127.0.0.1:{port}/health", timeout=1)
    assert not result.ok
    assert result.reason == "connection error: connection refused"
    assert result.latency_ms is None


def test_server_that_accepts_but_never_responds_times_out():
    # A real local socket that completes the TCP handshake (via the listen
    # backlog) but never sends an HTTP response, like a hung process.
    with socket.socket() as srv:
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        start = time.monotonic()
        result = check_http(f"http://127.0.0.1:{port}/health", timeout=0.3)
        elapsed = time.monotonic() - start
    assert not result.ok
    assert result.reason == "timeout after 0.3s (no response)"
    assert elapsed < 2, "the timeout must bound how long a check can take"


def test_connect_timeout_is_reported_as_timeout():
    # Connect-phase timeouts are wrapped in URLError by urllib.
    with mock.patch.object(healthcheck._OPENER, "open",
                           side_effect=urllib.error.URLError(TimeoutError("timed out"))):
        result = check_http("http://10.255.255.1/health", timeout=2)
    assert not result.ok
    assert result.reason == "timeout after 2s (connect)"
