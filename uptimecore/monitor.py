"""Health-check loop and the per-service state machine.

    HEALTHY --fail--> FAILING --(threshold reached)--> RECOVERING
       ^                 |                                 |
       +------ ok -------+                                 |
       +------------- verified healthy after restart ------+
       |                                                   | gave up
       +------------------- ok ----------------------- UNHEALTHY

An incident opens when a service reaches the failure threshold and is written
to the log exactly once, when recovery finishes (success or failure). While a
service is RECOVERING or UNHEALTHY, more failed checks do not open new incidents.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from enum import Enum

from .config import Config, ServiceConfig
from .healthcheck import CheckResult, check_http
from .incidents import IncidentLog, iso
from .recovery import RecoveryManager

log = logging.getLogger("uptimecore.monitor")

Checker = Callable[[str, float], CheckResult]


class Status(str, Enum):
    UNKNOWN = "UNKNOWN"
    HEALTHY = "HEALTHY"
    FAILING = "FAILING"        # failed checks, but below the threshold
    RECOVERING = "RECOVERING"  # declared unhealthy, recovery in progress
    UNHEALTHY = "UNHEALTHY"    # recovery failed or disabled; needs a human


@dataclass
class ServiceState:
    config: ServiceConfig
    status: Status = Status.UNKNOWN
    consecutive_failures: int = 0
    last_latency_ms: float | None = None
    last_reason: str | None = None
    last_checked: float | None = None
    first_failure_wall: float | None = None
    first_failure_mono: float | None = None


class Monitor:
    def __init__(
        self,
        config: Config,
        recovery: RecoveryManager,
        incident_log: IncidentLog,
        checker: Checker = check_http,
        wall_clock: Callable[[], float] = time.time,
        mono_clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self.recovery = recovery
        self.incident_log = incident_log
        self.checker = checker
        self._wall = wall_clock
        self._mono = mono_clock
        self._lock = threading.Lock()
        self.states = {s.name: ServiceState(s) for s in config.services}
        self.incidents_detected = 0
        self.recoveries_succeeded = 0
        self.recoveries_failed = 0
        self.recent_incidents: deque[dict] = deque(incident_log.tail(10), maxlen=10)

    # ---- one health check ------------------------------------------------

    def check_service(self, name: str) -> None:
        state = self.states[name]
        svc = state.config
        result = self.checker(svc.health_url, self.config.http_timeout)
        now_wall, now_mono = self._wall(), self._mono()

        with self._lock:
            state.last_checked = now_wall
            state.last_latency_ms = result.latency_ms

            if result.ok:
                if state.status == Status.UNHEALTHY:
                    log.info("%s: healthy again (recovered outside UptimeCore)", name)
                elif state.status == Status.FAILING:
                    log.info("%s: check passed again after %d failure(s)", name, state.consecutive_failures)
                self._mark_healthy(state)
                return

            state.consecutive_failures += 1
            state.last_reason = result.reason
            if state.consecutive_failures == 1:
                state.first_failure_wall, state.first_failure_mono = now_wall, now_mono

            if state.status in (Status.RECOVERING, Status.UNHEALTHY):
                return  # incident already open or reported: no duplicates

            if state.consecutive_failures < self.config.failure_threshold:
                state.status = Status.FAILING
                log.warning("%s: check failed (%d/%d): %s", name, state.consecutive_failures,
                            self.config.failure_threshold, result.reason)
                return

            state.status = Status.RECOVERING
            self.incidents_detected += 1
            detected_wall, detected_mono = now_wall, now_mono
            first_wall, first_mono = state.first_failure_wall, state.first_failure_mono
            failures = state.consecutive_failures

        log.error("%s: UNHEALTHY after %d consecutive failures (%s); starting recovery",
                  name, failures, result.reason)

        outcome = self.recovery.recover(
            svc, is_healthy=lambda: self.checker(svc.health_url, self.config.http_timeout).ok
        )
        end_wall, end_mono = self._wall(), self._mono()

        record = {
            "incident_id": f"{name}-{datetime.fromtimestamp(detected_wall, timezone.utc):%Y%m%dT%H%M%SZ}",
            "timestamp": iso(detected_wall),
            "service": name,
            "container": svc.container,
            "failure_reason": result.reason,
            "consecutive_failures": failures,
            "first_failure_at": iso(first_wall),
            "detected_at": iso(detected_wall),
            "resolved_at": iso(end_wall) if outcome.success else None,
            "recovery_action": outcome.action,
            "recovery_attempts": outcome.attempts,
            "recovery_outcome": "recovered" if outcome.success
                                else ("not_attempted" if outcome.attempts == 0 else "failed"),
            "recovery_error": outcome.error,
            # first failed check -> declared unhealthy
            "detection_seconds": round(detected_mono - first_mono, 2),
            # declared unhealthy -> verified healthy (or until recovery gave up)
            "recovery_duration_seconds": round(end_mono - detected_mono, 2),
            # first failed check -> verified healthy. A lower bound on real
            # downtime: the failure began up to one check interval earlier.
            "observed_downtime_seconds": round(end_mono - first_mono, 2) if outcome.success else None,
        }
        self.incident_log.append(record)

        with self._lock:
            self.recent_incidents.append(record)
            if outcome.success:
                self.recoveries_succeeded += 1
                self._mark_healthy(state)
                log.info("%s: RECOVERED via `%s` in %.2fs (%d attempt(s)); observed downtime %.2fs",
                         name, outcome.action, record["recovery_duration_seconds"],
                         outcome.attempts, record["observed_downtime_seconds"])
            else:
                self.recoveries_failed += 1
                state.status = Status.UNHEALTHY
                log.critical("%s: recovery FAILED after %d attempt(s): %s; manual intervention needed",
                             name, outcome.attempts, outcome.error)

    @staticmethod
    def _mark_healthy(state: ServiceState) -> None:
        state.status = Status.HEALTHY
        state.consecutive_failures = 0
        state.last_reason = None
        state.first_failure_wall = state.first_failure_mono = None

    # ---- background loop -------------------------------------------------

    def start(self, stop: threading.Event) -> list[threading.Thread]:
        """One thread per service, so recovering one never delays checks on the other."""
        threads = [
            threading.Thread(target=self._loop, args=(name, stop), name=f"check-{name}", daemon=True)
            for name in self.states
        ]
        for t in threads:
            t.start()
        return threads

    def _loop(self, name: str, stop: threading.Event) -> None:
        while not stop.is_set():
            started = time.monotonic()
            try:
                self.check_service(name)
            except Exception:  # never let one bad check kill the monitor
                log.exception("%s: unexpected error during check", name)
            stop.wait(max(0.0, self.config.check_interval - (time.monotonic() - started)))

    # ---- read-only view for the dashboard -------------------------------

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "services": [replace(s) for s in self.states.values()],
                "incidents_detected": self.incidents_detected,
                "recoveries_succeeded": self.recoveries_succeeded,
                "recoveries_failed": self.recoveries_failed,
                "recent_incidents": list(self.recent_incidents),
            }
