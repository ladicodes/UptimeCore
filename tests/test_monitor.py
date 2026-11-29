import json

from tests.conftest import TIMEOUT, FakeDocker
from uptimecore.monitor import Status


def read_log(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def test_healthy_service_detected(make_monitor):
    mon, _, docker = make_monitor()
    mon.check_service("app1")
    state = mon.states["app1"]
    assert state.status == Status.HEALTHY
    assert state.last_latency_ms == 3.0
    assert docker.restarts == []


def test_single_failure_is_below_threshold(make_monitor, config):
    mon, svc, docker = make_monitor()
    svc.healthy["app1"] = False
    mon.check_service("app1")
    assert mon.states["app1"].status == Status.FAILING
    assert mon.states["app1"].consecutive_failures == 1
    assert docker.restarts == []
    assert mon.incidents_detected == 0
    assert not config.incident_log.exists()


def test_failure_then_success_resets_counter(make_monitor):
    mon, svc, docker = make_monitor()
    svc.healthy["app1"] = False
    mon.check_service("app1")
    svc.healthy["app1"] = True
    mon.check_service("app1")
    svc.healthy["app1"] = False
    mon.check_service("app1")
    # Two failures, but not consecutive: no incident.
    assert mon.states["app1"].consecutive_failures == 1
    assert docker.restarts == []


def test_two_consecutive_failures_trigger_recovery(make_monitor, config):
    mon, svc, _ = make_monitor()
    docker = FakeDocker(on_restart=lambda c: svc.healthy.__setitem__("app1", True))
    mon.recovery.docker = docker
    svc.healthy["app1"] = False

    mon.check_service("app1")
    mon.check_service("app1")

    assert docker.restarts == ["uptimecore-app1"]
    assert mon.states["app1"].status == Status.HEALTHY
    assert mon.incidents_detected == 1
    assert mon.recoveries_succeeded == 1
    [incident] = read_log(config.incident_log)
    assert incident["service"] == "app1"
    assert incident["recovery_outcome"] == "recovered"
    assert incident["recovery_action"] == "docker restart -t 5 uptimecore-app1"
    assert incident["failure_reason"] == "connection error: connection refused"
    assert incident["recovery_duration_seconds"] >= 0
    assert incident["observed_downtime_seconds"] >= incident["recovery_duration_seconds"]


def test_timeout_failures_are_detected_with_reason(make_monitor, config):
    mon, svc, _ = make_monitor(max_recovery_attempts=0)
    svc.healthy["app2"] = False
    svc.failure["app2"] = TIMEOUT
    mon.check_service("app2")
    mon.check_service("app2")
    [incident] = read_log(config.incident_log)
    assert incident["failure_reason"].startswith("timeout")
    assert incident["recovery_outcome"] == "not_attempted"
    assert mon.states["app2"].status == Status.UNHEALTHY


def test_failed_recovery_marks_unhealthy_and_logs_once(make_monitor, config):
    docker = FakeDocker()  # restarts "succeed" but the service never comes back
    mon, svc, _ = make_monitor(docker=docker)
    svc.healthy["app1"] = False

    for _ in range(6):  # keep failing well past the threshold
        mon.check_service("app1")

    assert mon.states["app1"].status == Status.UNHEALTHY
    assert len(docker.restarts) == config.max_recovery_attempts  # no infinite loop
    assert mon.recoveries_failed == 1
    incidents = read_log(config.incident_log)
    assert len(incidents) == 1, "repeated failed checks must not create duplicate incidents"
    assert incidents[0]["recovery_outcome"] == "failed"
    assert incidents[0]["resolved_at"] is None


def test_unhealthy_service_that_comes_back_is_healthy_again(make_monitor):
    mon, svc, _ = make_monitor(max_recovery_attempts=0)
    svc.healthy["app1"] = False
    mon.check_service("app1")
    mon.check_service("app1")
    assert mon.states["app1"].status == Status.UNHEALTHY
    svc.healthy["app1"] = True
    mon.check_service("app1")
    assert mon.states["app1"].status == Status.HEALTHY


def test_new_outage_after_recovery_is_a_new_incident(make_monitor, config):
    mon, svc, _ = make_monitor()
    mon.recovery.docker = FakeDocker(on_restart=lambda c: svc.healthy.__setitem__("app1", True))
    for _ in range(2):
        svc.healthy["app1"] = False
        mon.check_service("app1")
        mon.check_service("app1")
    assert len(read_log(config.incident_log)) == 2
    assert mon.recoveries_succeeded == 2


def test_services_are_tracked_independently(make_monitor):
    mon, svc, docker = make_monitor()
    svc.healthy["app1"] = False
    mon.check_service("app1")
    mon.check_service("app2")
    assert mon.states["app1"].status == Status.FAILING
    assert mon.states["app2"].status == Status.HEALTHY


def test_incident_history_is_loaded_from_existing_log(make_monitor, config):
    config.incident_log.write_text(json.dumps({"service": "app1", "recovery_outcome": "recovered"}) + "\n")
    mon, _, _ = make_monitor()
    assert mon.snapshot()["recent_incidents"][0]["service"] == "app1"
