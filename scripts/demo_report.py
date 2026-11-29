#!/usr/bin/env python3
"""Combine the failure-injection time, the incident record and the traffic log
into one measured summary of the demo. Used by scripts/demo.sh.

    python3 scripts/demo_report.py MODE INJECTED_EPOCH STOPPED_EPOCH INCIDENTS.jsonl TRAFFIC.json OUT.md

INJECTED is when `docker stop|kill` was issued; STOPPED is when it returned,
i.e. the container had exited. A graceful stop keeps serving briefly, so
outage timings are measured from STOPPED.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from traffic import summarize  # noqa: E402


def epoch(iso_ts: str) -> float:
    return datetime.fromisoformat(iso_ts).timestamp()


def main() -> int:
    mode = sys.argv[1]
    injected_at, failure_at = float(sys.argv[2]), float(sys.argv[3])
    incidents = [json.loads(l) for l in Path(sys.argv[4]).read_text().splitlines() if l.strip()]
    traffic = json.loads(Path(sys.argv[5]).read_text())
    out = Path(sys.argv[6])

    inc = next((i for i in incidents if epoch(i["detected_at"]) >= injected_at), None)
    if inc is None:
        print("no incident recorded after the failure was injected", file=sys.stderr)
        return 1

    detected = epoch(inc["detected_at"])
    resolved = epoch(inc["resolved_at"]) if inc["resolved_at"] else None
    rows = traffic["rows"]
    before = [r for r in rows if r["t"] < injected_at]
    stopping = [r for r in rows if injected_at <= r["t"] < failure_at]
    during = [r for r in rows if failure_at <= r["t"] < (resolved or float("inf"))]
    after = [r for r in rows if resolved and r["t"] >= resolved]
    total = summarize(rows)

    def phase(name: str, part: list[dict]) -> str:
        s = summarize(part)
        if not part:
            return f"| {name} | 0 | - | - | - | - |"
        return (f"| {name} | {s['requests']} | {s['success_rate_percent']}% | {s['by_instance']} "
                f"| {s['latency_ms']['p95']} | {s['latency_ms']['max']} |")

    lines = [
        f"# Demo results ({datetime.fromtimestamp(failure_at):%Y-%m-%d %H:%M:%S} local time)",
        "",
        f"Measured, not estimated. Failure injected with `docker {mode} uptimecore-app1`.",
        "",
        "## Recovery timeline",
        "",
        "| Metric | Seconds |",
        "|---|---|",
        f"| `docker {mode}` issued -> container exited | {failure_at - injected_at:.2f} |",
        f"| Container exited -> UptimeCore declared app1 unhealthy (time to detect) | {detected - failure_at:.2f} |",
        f"| Declared unhealthy -> verified healthy (time to recover) | {inc['recovery_duration_seconds']:.2f} |",
    ]
    if resolved:
        lines.append(f"| Container exited -> verified healthy (app1 outage, end to end) | {resolved - failure_at:.2f} |")
    lines += [
        "",
        f"Incident: outcome `{inc['recovery_outcome']}`, action `{inc['recovery_action']}`, "
        f"attempts {inc['recovery_attempts']}, reason `{inc['failure_reason']}`.",
        "",
        "## Client traffic through Nginx",
        "",
        f"Overall: **{total['succeeded']}/{total['requests']} succeeded "
        f"({total['success_rate_percent']}%)**, {total['slow_requests_over_500ms']} requests over 500 ms, "
        f"p50 {total['latency_ms']['p50']} ms, p95 {total['latency_ms']['p95']} ms, max {total['latency_ms']['max']} ms.",
        "",
        "| Phase | Requests | Success | Served by | p95 ms | max ms |",
        "|---|---|---|---|---|---|",
        phase("Before failure", before),
        phase(f"`docker {mode}` in progress", stopping),
        phase("app1 down (exited -> recovered)", during),
        phase("After recovery", after),
        "",
    ]
    if total["errors"]:
        lines += ["Errors seen by clients:", "", *[f"- `{k}`: {v}" for k, v in total["errors"].items()], ""]
    lines += ["Raw incident record:", "", "```json", json.dumps(inc, indent=2), "```", ""]

    out.write_text("\n".join(lines))
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
