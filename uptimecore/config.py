"""Configuration for UptimeCore.

The set of containers UptimeCore may act on is fixed in code (ALLOWED_CONTAINERS).
Configuration can choose which of those to watch, but cannot add new ones.
"""

from __future__ import annotations

import os
import platform
from dataclasses import dataclass, field
from pathlib import Path

# The only containers recovery actions may ever target.
ALLOWED_CONTAINERS: frozenset[str] = frozenset({"uptimecore-app1", "uptimecore-app2"})


@dataclass(frozen=True)
class ServiceConfig:
    name: str          # display name, e.g. "app1"
    container: str     # Docker container name, must be in ALLOWED_CONTAINERS
    health_url: str    # checked directly, bypassing Nginx

    def __post_init__(self) -> None:
        if self.container not in ALLOWED_CONTAINERS:
            raise ValueError(
                f"container {self.container!r} is not in the recovery allowlist "
                f"{sorted(ALLOWED_CONTAINERS)}"
            )


DEFAULT_SERVICES: tuple[ServiceConfig, ...] = (
    ServiceConfig("app1", "uptimecore-app1", "http://127.0.0.1:5001/health"),
    ServiceConfig("app2", "uptimecore-app2", "http://127.0.0.1:5002/health"),
)


def default_disk_path() -> str:
    # On macOS "/" is the read-only system volume; user data (and Docker's disk
    # image) lives on the Data volume, which is the number that matters.
    mac_data = "/System/Volumes/Data"
    if platform.system() == "Darwin" and os.path.isdir(mac_data):
        return mac_data
    return "/"


@dataclass(frozen=True)
class Config:
    services: tuple[ServiceConfig, ...] = DEFAULT_SERVICES

    # Health checking
    check_interval: float = 5.0        # seconds between checks of each service
    http_timeout: float = 2.0          # per-check timeout (connect + read)
    failure_threshold: int = 2         # consecutive failures before "unhealthy"

    # Recovery
    max_recovery_attempts: int = 3     # restarts per incident before giving up
    verify_timeout: float = 20.0       # how long to wait for health after a restart
    verify_poll_interval: float = 0.5
    restart_timeout: int = 5           # `docker restart -t`, grace period before SIGKILL
    max_restarts_per_window: int = 5   # restart budget per container...
    restart_window: float = 600.0      # ...within this many seconds

    # Resource warnings (percent)
    cpu_warn: float = 85.0
    memory_warn: float = 90.0
    disk_warn: float = 90.0
    disk_path: str = field(default_factory=default_disk_path)

    incident_log: Path = Path("logs/incidents.jsonl")

    def __post_init__(self) -> None:
        if self.failure_threshold < 1:
            raise ValueError("failure_threshold must be >= 1")
        if self.max_recovery_attempts < 0:
            raise ValueError("max_recovery_attempts must be >= 0")
        names = [s.name for s in self.services]
        if len(names) != len(set(names)):
            raise ValueError("service names must be unique")
