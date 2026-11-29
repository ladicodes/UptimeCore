#!/usr/bin/env python3
"""Generate steady HTTP traffic through Nginx and measure what clients see.

Standard library only. A request counts as a success only if it returns
HTTP 200 within --timeout seconds.

    python3 scripts/traffic.py --duration 60 --rate 10 --json logs/traffic.json
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
import urllib.error
import urllib.request
from collections import Counter

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def one_request(url: str, timeout: float) -> dict:
    start = time.perf_counter()
    row = {"t": time.time(), "ok": False, "instance": None, "status": None, "error": None}
    try:
        with OPENER.open(url, timeout=timeout) as resp:
            body = json.loads(resp.read())
            row.update(ok=resp.status == 200, status=resp.status, instance=body.get("instance"))
    except urllib.error.HTTPError as exc:
        row.update(status=exc.code, error=f"HTTP {exc.code}")
    except Exception as exc:  # timeouts, refused, reset, bad body
        row["error"] = type(exc).__name__ + (f": {exc}" if str(exc) else "")
    row["latency_ms"] = round((time.perf_counter() - start) * 1000, 1)
    return row


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(pct / 100 * (len(ordered) - 1))))]


def summarize(rows: list[dict]) -> dict:
    lat = [r["latency_ms"] for r in rows]
    ok = sum(r["ok"] for r in rows)
    return {
        "requests": len(rows),
        "succeeded": ok,
        "failed": len(rows) - ok,
        "success_rate_percent": round(100 * ok / len(rows), 2) if rows else None,
        "by_instance": dict(Counter(r["instance"] or "error" for r in rows)),
        "latency_ms": {
            "p50": percentile(lat, 50), "p95": percentile(lat, 95), "p99": percentile(lat, 99),
            "max": max(lat, default=0.0), "mean": round(statistics.fmean(lat), 1) if lat else 0.0,
        },
        "slow_requests_over_500ms": sum(1 for v in lat if v > 500),
        "errors": dict(Counter(r["error"] for r in rows if r["error"])),
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default="http://127.0.0.1:8080/")
    p.add_argument("--duration", type=float, default=20.0, help="seconds")
    p.add_argument("--rate", type=float, default=10.0, help="requests per second (sequential)")
    p.add_argument("--timeout", type=float, default=5.0, help="client timeout per request")
    p.add_argument("--json", help="write per-request rows and the summary to this file")
    args = p.parse_args()

    rows: list[dict] = []
    interval = 1.0 / args.rate
    end = time.monotonic() + args.duration
    next_at = time.monotonic()
    print(f"sending ~{args.rate:g} req/s to {args.url} for {args.duration:g}s ...", flush=True)
    while time.monotonic() < end:
        rows.append(one_request(args.url, args.timeout))
        if not rows[-1]["ok"]:
            print(f"  {time.strftime('%H:%M:%S')} FAILED: {rows[-1]['error']}", flush=True)
        next_at += interval
        time.sleep(max(0.0, next_at - time.monotonic()))

    summary = summarize(rows)
    print(json.dumps(summary, indent=2))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"url": args.url, "rate": args.rate, "summary": summary, "rows": rows}, fh)


if __name__ == "__main__":
    main()
