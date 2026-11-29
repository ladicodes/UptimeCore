"""Resource metrics.

Two sources, kept deliberately separate:

* Host metrics come from psutil running in the UptimeCore process. On macOS
  that is the Mac itself, not the Linux VM that Docker Desktop runs containers in.
* Container metrics come from `docker stats` (cgroup accounting inside Docker's
  Linux environment), for the allowlisted app containers only.
"""

from __future__ import annotations

import logging
import platform
import threading
import time
from dataclasses import dataclass

import psutil

from .config import Config
from .docker_cli import DockerCLI, DockerError

log = logging.getLogger("uptimecore.metrics")


@dataclass(frozen=True)
class HostMetrics:
    label: str             # e.g. "host: Darwin 25.5.0 (arm64)"
    cpu_percent: float
    memory_percent: float
    memory_used_gb: float
    memory_total_gb: float
    disk_percent: float
    disk_path: str
    uptime_seconds: float


@dataclass(frozen=True)
class ContainerMetrics:
    container: str
    cpu_percent: float | None
    memory_percent: float | None
    memory_usage: str


def host_label() -> str:
    return f"host: {platform.system()} {platform.release()} ({platform.machine()})"


def collect_host_metrics(disk_path: str) -> HostMetrics:
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage(disk_path)
    return HostMetrics(
        label=host_label(),
        # interval=None: CPU usage since the previous call (non-blocking).
        cpu_percent=psutil.cpu_percent(interval=None),
        memory_percent=mem.percent,
        memory_used_gb=round((mem.total - mem.available) / 1e9, 1),
        memory_total_gb=round(mem.total / 1e9, 1),
        disk_percent=disk.percent,
        disk_path=disk_path,
        uptime_seconds=time.time() - psutil.boot_time(),
    )


def threshold_warnings(m: HostMetrics, config: Config) -> list[str]:
    warnings = []
    if m.cpu_percent >= config.cpu_warn:
        warnings.append(f"Host CPU {m.cpu_percent:.0f}% >= {config.cpu_warn:g}%")
    if m.memory_percent >= config.memory_warn:
        warnings.append(f"Host memory {m.memory_percent:.0f}% >= {config.memory_warn:g}%")
    if m.disk_percent >= config.disk_warn:
        warnings.append(f"Host disk {m.disk_path} {m.disk_percent:.0f}% >= {config.disk_warn:g}%")
    return warnings


def _pct(value: str | None) -> float | None:
    try:
        return float(str(value).rstrip("%"))
    except ValueError:
        return None  # e.g. "--" for a stopped container


def collect_container_metrics(docker: DockerCLI, containers: list[str]) -> dict[str, ContainerMetrics]:
    out = {}
    for row in docker.stats(containers):
        name = row.get("Name", "")
        out[name] = ContainerMetrics(
            container=name,
            cpu_percent=_pct(row.get("CPUPerc")),
            memory_percent=_pct(row.get("MemPerc")),
            memory_usage=row.get("MemUsage", "?"),
        )
    return out


class MetricsCollector:
    """Refreshes metrics in a background thread so the dashboard never blocks."""

    def __init__(self, config: Config, docker: DockerCLI, interval: float = 5.0) -> None:
        self.config = config
        self.docker = docker
        self.interval = interval
        self._lock = threading.Lock()
        self.host: HostMetrics | None = None
        self.containers: dict[str, ContainerMetrics] = {}
        self.container_error: str | None = None
        self.warnings: list[str] = []

    def collect_once(self) -> None:
        host = collect_host_metrics(self.config.disk_path)
        warnings = threshold_warnings(host, self.config)
        for w in set(warnings) - set(self.warnings):  # log each warning when it starts, not every cycle
            log.warning("resource threshold exceeded: %s", w)
        containers, error = {}, None
        try:
            containers = collect_container_metrics(self.docker, [s.container for s in self.config.services])
        except DockerError as exc:
            error = str(exc)
        with self._lock:
            self.host, self.warnings = host, warnings
            self.containers, self.container_error = containers, error

    def start(self, stop: threading.Event) -> threading.Thread:
        def loop() -> None:
            # psutil measures CPU between calls; take a short baseline so the
            # first reading is real rather than 0.0.
            psutil.cpu_percent(interval=0.5)
            while not stop.is_set():
                try:
                    self.collect_once()
                except Exception:
                    log.exception("metrics collection failed")
                stop.wait(self.interval)

        t = threading.Thread(target=loop, name="metrics", daemon=True)
        t.start()
        return t

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "host": self.host,
                "containers": dict(self.containers),
                "container_error": self.container_error,
                "warnings": list(self.warnings),
            }
