"""Shared fakes. Unit tests never touch real Docker or real sleeps."""

import subprocess

import pytest

from uptimecore.config import Config
from uptimecore.docker_cli import DockerCLI, DockerError
from uptimecore.healthcheck import CheckResult
from uptimecore.incidents import IncidentLog
from uptimecore.monitor import Monitor
from uptimecore.recovery import RecoveryManager

OK = CheckResult(True, 3.0)
REFUSED = CheckResult(False, None, "connection error: connection refused")
TIMEOUT = CheckResult(False, None, "timeout after 2s (no response)")


class FakeClock:
    """Monotonic + wall clock where sleep() just advances time."""

    def __init__(self, start: float = 1_700_000_000.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class FakeDocker:
    """Stands in for DockerCLI; records restarts and can be told to fail."""

    def __init__(self, fail_with: str | None = None, on_restart=None):
        self.restarts: list[str] = []
        self.fail_with = fail_with
        self.on_restart = on_restart

    def restart(self, container: str, stop_timeout: int = 5) -> str:
        self.restarts.append(container)
        if self.fail_with:
            raise DockerError(self.fail_with)
        if self.on_restart:
            self.on_restart(container)
        return f"docker restart -t {stop_timeout} {container}"


class FakeService:
    """A health endpoint whose answers the test controls; checks cost 1s of fake time."""

    def __init__(self, clock: FakeClock):
        self.clock = clock
        self.healthy = {"app1": True, "app2": True}
        self.failure = {"app1": REFUSED, "app2": REFUSED}
        self.calls = 0

    def __call__(self, url: str, timeout: float) -> CheckResult:
        self.calls += 1
        self.clock.sleep(0.01)
        name = "app1" if ":5001" in url else "app2"
        return OK if self.healthy[name] else self.failure[name]


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def config(tmp_path):
    return Config(incident_log=tmp_path / "incidents.jsonl", verify_timeout=10.0, verify_poll_interval=0.5)


@pytest.fixture
def make_monitor(config, clock):
    def build(docker=None, service=None, **overrides):
        cfg = Config(**{**config.__dict__, **overrides}) if overrides else config
        service = service or FakeService(clock)
        docker = docker or FakeDocker()
        recovery = RecoveryManager(cfg, docker, clock=clock, sleep=clock.sleep)
        mon = Monitor(cfg, recovery, IncidentLog(cfg.incident_log), checker=service,
                      wall_clock=clock, mono_clock=clock)
        return mon, service, docker

    return build


def completed(stdout="", stderr="", returncode=0):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)
