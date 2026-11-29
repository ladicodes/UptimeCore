"""HTTP health checks using only the standard library."""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

# Ignore HTTP(S)_PROXY environment variables: health checks must hit the
# service directly, never a proxy.
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    latency_ms: float | None   # None when no HTTP response was received
    reason: str | None = None  # why the check failed


def check_http(url: str, timeout: float) -> CheckResult:
    """GET `url`; healthy means HTTP 200 with JSON body {"status": "ok"}.

    `timeout` applies to the TCP connect and to each socket read.
    """
    start = time.perf_counter()

    def elapsed() -> float:
        return round((time.perf_counter() - start) * 1000, 1)

    try:
        with _OPENER.open(url, timeout=timeout) as resp:
            code = resp.status
            body = resp.read(4096)
            latency = elapsed()
    except urllib.error.HTTPError as exc:  # 4xx / 5xx: the server answered
        return CheckResult(False, elapsed(), f"HTTP {exc.code}")
    except urllib.error.URLError as exc:  # connect-phase failures
        if isinstance(exc.reason, TimeoutError):
            return CheckResult(False, None, f"timeout after {timeout:g}s (connect)")
        return CheckResult(False, None, f"connection error: {_describe(exc.reason)}")
    except TimeoutError:  # read timed out after connecting (socket.timeout is TimeoutError)
        return CheckResult(False, None, f"timeout after {timeout:g}s (no response)")
    except (ConnectionError, OSError) as exc:  # e.g. connection reset mid-response
        return CheckResult(False, None, f"connection error: {_describe(exc)}")

    if code != 200:  # e.g. 204: urllib only raises for 4xx/5xx
        return CheckResult(False, latency, f"HTTP {code}")
    try:
        status = json.loads(body).get("status")
    except (ValueError, AttributeError):
        return CheckResult(False, latency, "invalid health response body")
    if status != "ok":
        return CheckResult(False, latency, f"reported status {status!r}")
    return CheckResult(True, latency)


def _describe(err: object) -> str:
    if isinstance(err, ConnectionRefusedError):
        return "connection refused"
    if isinstance(err, ConnectionResetError):
        return "connection reset"
    if isinstance(err, socket.gaierror):
        return "DNS lookup failed"
    return str(err)
