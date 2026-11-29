"""Entry point: python -m uptimecore [--headless] [options]"""

from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading
import time
from pathlib import Path

from .config import Config
from .docker_cli import DockerCLI
from .incidents import IncidentLog
from .metrics import MetricsCollector
from .monitor import Monitor
from .recovery import RecoveryManager


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    d = Config()
    p = argparse.ArgumentParser(prog="uptimecore", description="Monitor and auto-recover the demo services.")
    p.add_argument("--headless", action="store_true", help="log events to stdout instead of the dashboard")
    p.add_argument("--duration", type=float, help="exit after this many seconds (default: run until Ctrl+C)")
    p.add_argument("--interval", type=float, default=d.check_interval, help="seconds between checks")
    p.add_argument("--timeout", type=float, default=d.http_timeout, help="HTTP health-check timeout")
    p.add_argument("--threshold", type=int, default=d.failure_threshold, help="consecutive failures before unhealthy")
    p.add_argument("--max-attempts", type=int, default=d.max_recovery_attempts, help="restarts per incident (0 disables recovery)")
    p.add_argument("--cpu-warn", type=float, default=d.cpu_warn, help="host CPU warning threshold (%%)")
    p.add_argument("--memory-warn", type=float, default=d.memory_warn, help="host memory warning threshold (%%)")
    p.add_argument("--disk-warn", type=float, default=d.disk_warn, help="host disk warning threshold (%%)")
    p.add_argument("--incident-log", type=Path, default=d.incident_log)
    return p.parse_args(argv)


def setup_logging(headless: bool) -> None:
    Path("logs").mkdir(exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)-8s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    file_handler = logging.FileHandler("logs/uptimecore.log")
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)
    if headless:  # in dashboard mode stdout belongs to the dashboard
        console = logging.StreamHandler(sys.stdout)
        console.setFormatter(fmt)
        root.addHandler(console)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config = Config(
        check_interval=args.interval, http_timeout=args.timeout, failure_threshold=args.threshold,
        max_recovery_attempts=args.max_attempts, cpu_warn=args.cpu_warn,
        memory_warn=args.memory_warn, disk_warn=args.disk_warn, incident_log=args.incident_log,
    )
    setup_logging(args.headless)
    log = logging.getLogger("uptimecore")

    docker = DockerCLI()
    if not docker.available():
        log.warning("docker CLI not found: monitoring works, but recovery and container metrics will fail")

    monitor = Monitor(config, RecoveryManager(config, docker), IncidentLog(config.incident_log))
    metrics = MetricsCollector(config, docker, interval=config.check_interval)

    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())

    log.info("UptimeCore starting: services=%s interval=%gs threshold=%d max_attempts=%d",
             [s.name for s in config.services], config.check_interval,
             config.failure_threshold, config.max_recovery_attempts)
    threads = monitor.start(stop)
    threads.append(metrics.start(stop))

    try:
        if args.headless:
            _run_headless(metrics, stop, args.duration)
        else:
            from .dashboard import run_dashboard
            run_dashboard(monitor, metrics, stop, args.duration)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        for t in threads:
            t.join(timeout=config.verify_timeout + 5)
        snap = monitor.snapshot()
        log.info("UptimeCore stopped: incidents=%d recovered=%d failed=%d", snap["incidents_detected"],
                 snap["recoveries_succeeded"], snap["recoveries_failed"])
    return 0


def _run_headless(metrics: MetricsCollector, stop: threading.Event, duration: float | None) -> None:
    log = logging.getLogger("uptimecore.metrics")
    deadline = None if duration is None else time.monotonic() + duration
    next_report = time.monotonic() + 1.0
    while not stop.is_set():
        now = time.monotonic()
        if deadline and now >= deadline:
            return
        if now >= next_report:
            snap = metrics.snapshot()
            h = snap["host"]
            if h:
                log.info("%s cpu=%.1f%% mem=%.1f%% disk(%s)=%.1f%%", h.label, h.cpu_percent,
                         h.memory_percent, h.disk_path, h.disk_percent)
            for c in snap["containers"].values():
                log.info("container: %s cpu=%s mem=%s (%s)", c.container, c.cpu_percent,
                         c.memory_percent, c.memory_usage)
            next_report = now + 30.0
        stop.wait(0.5)


if __name__ == "__main__":
    sys.exit(main())
