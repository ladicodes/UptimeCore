import subprocess

import pytest

from tests.conftest import FakeClock, FakeDocker, completed
from uptimecore.config import DEFAULT_SERVICES, Config, ServiceConfig
from uptimecore.docker_cli import DockerCLI, DockerError
from uptimecore.recovery import RecoveryManager

APP1 = DEFAULT_SERVICES[0]


def manager(docker, clock, **cfg):
    config = Config(verify_timeout=10.0, verify_poll_interval=0.5, **cfg)
    return RecoveryManager(config, docker, clock=clock, sleep=clock.sleep)


def test_successful_recovery_on_first_attempt():
    clock = FakeClock()
    docker = FakeDocker()
    healthy_after = clock() + 2.0  # container takes ~2s to boot
    result = manager(docker, clock).recover(APP1, is_healthy=lambda: clock() >= healthy_after)
    assert result.success
    assert result.attempts == 1
    assert docker.restarts == ["uptimecore-app1"]
    assert result.action == "docker restart -t 5 uptimecore-app1"
    assert 2.0 <= result.duration_seconds <= 2.5


def test_recovery_succeeds_on_a_later_attempt():
    clock = FakeClock()
    docker = FakeDocker()
    result = manager(docker, clock).recover(APP1, is_healthy=lambda: len(docker.restarts) >= 2)
    assert result.success
    assert result.attempts == 2


def test_failed_recovery_stops_at_retry_limit():
    clock = FakeClock()
    docker = FakeDocker()
    result = manager(docker, clock, max_recovery_attempts=3).recover(APP1, is_healthy=lambda: False)
    assert not result.success
    assert result.attempts == 3
    assert len(docker.restarts) == 3
    assert "not healthy within 10s" in result.error


def test_docker_error_counts_as_failed_attempt():
    clock = FakeClock()
    docker = FakeDocker(fail_with="Cannot connect to the Docker daemon")
    result = manager(docker, clock, max_recovery_attempts=2).recover(APP1, is_healthy=lambda: True)
    assert not result.success
    assert result.attempts == 2
    assert "Cannot connect to the Docker daemon" in result.error
    assert result.action == "docker restart -t 5 uptimecore-app1"  # what was attempted


def test_restart_budget_prevents_restart_loops_across_incidents():
    clock = FakeClock()
    docker = FakeDocker()
    mgr = manager(docker, clock, max_recovery_attempts=1, max_restarts_per_window=2, restart_window=600)
    assert mgr.recover(APP1, lambda: True).success
    assert mgr.recover(APP1, lambda: True).success
    third = mgr.recover(APP1, lambda: True)  # container keeps crashing: stop restarting it
    assert not third.success
    assert third.attempts == 0
    assert "budget exhausted" in third.error
    assert len(docker.restarts) == 2

    clock.sleep(601)  # budget refills once old restarts leave the window
    assert mgr.recover(APP1, lambda: True).success


def test_recovery_disabled():
    docker = FakeDocker()
    result = manager(docker, FakeClock(), max_recovery_attempts=0).recover(APP1, lambda: True)
    assert not result.success and result.attempts == 0
    assert docker.restarts == []


# ---- the real DockerCLI wrapper, with subprocess mocked ----

def test_docker_cli_builds_fixed_argument_list_without_shell():
    calls = []

    def runner(args, **kwargs):
        calls.append((args, kwargs))
        return completed()

    action = DockerCLI(runner=runner).restart("uptimecore-app2", 5)
    args, kwargs = calls[0]
    assert args == ["docker", "restart", "-t", "5", "uptimecore-app2"]
    assert "shell" not in kwargs  # defaults to False: no shell interpretation
    assert action == "docker restart -t 5 uptimecore-app2"


@pytest.mark.parametrize("name", ["uptimecore-nginx", "postgres", "uptimecore-app1; rm -rf /", ""])
def test_docker_cli_refuses_non_allowlisted_containers(name):
    runner_called = []
    cli = DockerCLI(runner=lambda *a, **k: runner_called.append(1))
    with pytest.raises(DockerError, match="non-allowlisted"):
        cli.restart(name)
    with pytest.raises(DockerError, match="non-allowlisted"):
        cli.stats([name])
    assert runner_called == []


def test_config_rejects_non_allowlisted_service():
    with pytest.raises(ValueError, match="allowlist"):
        ServiceConfig("db", "postgres", "http://127.0.0.1:5432/health")


def test_docker_cli_surfaces_errors():
    cli = DockerCLI(runner=lambda *a, **k: completed(stderr="No such container", returncode=1))
    with pytest.raises(DockerError, match="No such container"):
        cli.restart("uptimecore-app1")


def test_docker_cli_missing_binary_and_timeout():
    def missing(*a, **k):
        raise FileNotFoundError

    def hang(*a, **k):
        raise subprocess.TimeoutExpired(cmd="docker", timeout=35)

    with pytest.raises(DockerError, match="not found"):
        DockerCLI(runner=missing).restart("uptimecore-app1")
    with pytest.raises(DockerError, match="timed out"):
        DockerCLI(runner=hang).restart("uptimecore-app1")
