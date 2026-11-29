"""Terminal dashboard (Rich). Read-only: it only renders snapshots."""

from __future__ import annotations

import threading
import time
from datetime import datetime

from rich.console import Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from .metrics import MetricsCollector
from .monitor import Monitor, Status

STATUS_STYLE = {
    Status.UNKNOWN: "dim",
    Status.HEALTHY: "bold green",
    Status.FAILING: "bold yellow",
    Status.RECOVERING: "bold magenta",
    Status.UNHEALTHY: "bold red",
}


def _pct_style(value: float | None, warn: float) -> str:
    if value is None:
        return "dim"
    return "bold red" if value >= warn else ("yellow" if value >= warn * 0.8 else "green")


def _fmt_pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1f}%"


def _uptime(seconds: float) -> str:
    days, rem = divmod(int(seconds), 86400)
    hours, rem = divmod(rem, 3600)
    return f"{days}d {hours}h {rem // 60}m"


def _secs(value) -> str:
    return "-" if not isinstance(value, (int, float)) else f"{value:.1f}s"


def _clock(iso_ts: str | None) -> str:
    try:
        return datetime.fromisoformat(iso_ts).astimezone().strftime("%H:%M:%S")
    except (TypeError, ValueError):
        return "-"


def render(mon: dict, met: dict, config) -> Group:
    # Services
    services = Table(title="Services (direct health checks, bypassing Nginx)", expand=True)
    for col in ("Service", "Container", "Status", "Latency", "Failures", "Last error"):
        services.add_column(col)
    for s in mon["services"]:
        status = s.status.value
        if s.status == Status.FAILING:
            status += f" {s.consecutive_failures}/{config.failure_threshold}"
        latency = "-" if s.last_latency_ms is None else f"{s.last_latency_ms:.1f} ms"
        services.add_row(
            s.config.name, s.config.container, Text(status, style=STATUS_STYLE[s.status]),
            latency, str(s.consecutive_failures), s.last_reason or "",
        )

    # Resources: host and containers are labelled separately on purpose.
    resources = Table(title="Resources", expand=True)
    for col in ("Source", "CPU", "Memory", "Disk", "Uptime"):
        resources.add_column(col)
    host = met["host"]
    if host:
        resources.add_row(
            host.label,
            Text(_fmt_pct(host.cpu_percent), style=_pct_style(host.cpu_percent, config.cpu_warn)),
            Text(f"{_fmt_pct(host.memory_percent)} ({host.memory_used_gb}/{host.memory_total_gb} GB)",
                 style=_pct_style(host.memory_percent, config.memory_warn)),
            Text(f"{_fmt_pct(host.disk_percent)} ({host.disk_path})",
                 style=_pct_style(host.disk_percent, config.disk_warn)),
            _uptime(host.uptime_seconds),
        )
    else:
        resources.add_row("host", "collecting...", "", "", "")
    for svc in config.services:
        c = met["containers"].get(svc.container)
        if c:
            resources.add_row(f"container: {c.container} (docker stats)", _fmt_pct(c.cpu_percent),
                              f"{_fmt_pct(c.memory_percent)} ({c.memory_usage})", "-", "-")
        else:
            resources.add_row(f"container: {svc.container}", "n/a", "n/a", "-", "-", style="dim")
    if met["container_error"]:
        resources.caption = f"container metrics unavailable: {met['container_error']}"

    # Counters
    counters = Text.assemble(
        ("Incidents detected: ", "bold"), str(mon["incidents_detected"]), "    ",
        ("Successful recoveries: ", "bold"), (str(mon["recoveries_succeeded"]), "green"), "    ",
        ("Failed recoveries: ", "bold"), (str(mon["recoveries_failed"]), "red"), "    ",
        ("(since monitor start)", "dim"),
    )

    # Incident history
    history = Table(title=f"Recent incidents ({config.incident_log})", expand=True)
    for col in ("Detected", "Service", "Reason", "Action", "Outcome", "Detect", "Recover", "Downtime*"):
        history.add_column(col)
    # Records come from a file on disk, so tolerate missing or odd fields
    # instead of letting one bad line crash the dashboard (and the monitor).
    for inc in reversed(mon["recent_incidents"][-5:]):
        outcome = str(inc.get("recovery_outcome", "?"))
        history.add_row(
            _clock(inc.get("detected_at")), str(inc.get("service", "?")),
            str(inc.get("failure_reason") or ""), str(inc.get("recovery_action", "?")),
            Text(outcome, style="green" if outcome == "recovered" else "red"),
            _secs(inc.get("detection_seconds")), _secs(inc.get("recovery_duration_seconds")),
            _secs(inc.get("observed_downtime_seconds")),
        )
    if not mon["recent_incidents"]:
        history.add_row("-", "no incidents recorded", "", "", "", "", "", "")
    history.caption = "*from the first failed check; real downtime can start up to one check interval earlier"

    parts = [services, resources, counters, history]
    if met["warnings"]:
        parts.insert(2, Panel("\n".join(met["warnings"]), title="WARNINGS", style="bold red"))

    header = Text.assemble(
        ("UptimeCore", "bold cyan"),
        f"  {datetime.now():%Y-%m-%d %H:%M:%S}  |  check every {config.check_interval:g}s, "
        f"unhealthy after {config.failure_threshold} failures, max {config.max_recovery_attempts} "
        "restarts/incident  |  Ctrl+C to quit",
    )
    return Group(header, *parts)


def run_dashboard(monitor: Monitor, metrics: MetricsCollector, stop: threading.Event,
                  duration: float | None = None) -> None:
    deadline = None if duration is None else time.monotonic() + duration
    with Live(render(monitor.snapshot(), metrics.snapshot(), monitor.config),
              refresh_per_second=2, screen=False) as live:
        while not stop.is_set():
            if deadline and time.monotonic() >= deadline:
                break
            live.update(render(monitor.snapshot(), metrics.snapshot(), monitor.config))
            stop.wait(1.0)
