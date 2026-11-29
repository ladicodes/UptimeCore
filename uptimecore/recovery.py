"""Automated recovery: restart an unhealthy container and verify it comes back.

Two limits stop restart loops:
  * max_recovery_attempts: restarts per incident before giving up
  * max_restarts_per_window: restarts per container across all incidents in a
    sliding time window, which catches a container that keeps "recovering"
    and then crashing again.
"""

from __future__ import annotations

import logging
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

from .config import Config, ServiceConfig
from .docker_cli import DockerCLI, DockerError

log = logging.getLogger("uptimecore.recovery")

RETRY_BACKOFF_SECONDS = 2.0


@dataclass(frozen=True)
class RecoveryResult:
    success: bool
    attempts: int
    action: str            # the command that was run, or "none"
    duration_seconds: float
    error: str | None = None


class RecoveryManager:
    def __init__(
        self,
        config: Config,
        docker: DockerCLI,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.config = config
        self.docker = docker
        self._clock = clock
        self._sleep = sleep
        self._restarts: dict[str, deque[float]] = {}

    def _budget_left(self, container: str) -> int:
        history = self._restarts.setdefault(container, deque())
        cutoff = self._clock() - self.config.restart_window
        while history and history[0] < cutoff:
            history.popleft()
        return self.config.max_restarts_per_window - len(history)

    def _wait_until_healthy(self, is_healthy: Callable[[], bool]) -> bool:
        deadline = self._clock() + self.config.verify_timeout
        while self._clock() < deadline:
            if is_healthy():
                return True
            self._sleep(self.config.verify_poll_interval)
        return False

    def recover(self, service: ServiceConfig, is_healthy: Callable[[], bool]) -> RecoveryResult:
        cfg = self.config
        start = self._clock()
        attempts = 0
        action = "none"
        error: str | None = None

        if cfg.max_recovery_attempts == 0:
            return RecoveryResult(False, 0, action, 0.0, "automatic recovery disabled")

        while attempts < cfg.max_recovery_attempts:
            if self._budget_left(service.container) <= 0:
                error = (
                    f"restart budget exhausted ({cfg.max_restarts_per_window} restarts "
                    f"per {cfg.restart_window:g}s)"
                )
                break
            if attempts > 0:
                self._sleep(RETRY_BACKOFF_SECONDS)
            attempts += 1
            action = f"docker restart -t {cfg.restart_timeout} {service.container}"  # recorded even if it fails
            self._restarts[service.container].append(self._clock())
            log.info("%s: recovery attempt %d/%d", service.name, attempts, cfg.max_recovery_attempts)
            try:
                action = self.docker.restart(service.container, cfg.restart_timeout)
            except DockerError as exc:
                error = f"restart failed: {exc}"
                log.warning("%s: %s", service.name, error)
                continue
            if self._wait_until_healthy(is_healthy):
                return RecoveryResult(True, attempts, action, round(self._clock() - start, 2))
            error = f"not healthy within {cfg.verify_timeout:g}s of restart"
            log.warning("%s: %s", service.name, error)

        return RecoveryResult(False, attempts, action, round(self._clock() - start, 2), error)
