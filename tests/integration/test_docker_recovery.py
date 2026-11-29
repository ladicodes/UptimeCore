"""Real Docker integration test: stop a container and let UptimeCore recover it.

Requires the stack to be running (./scripts/start.sh). Skipped unless
UPTIMECORE_INTEGRATION=1, so `pytest` alone never touches Docker.
"""

import json
import os
import subprocess
import time

import pytest

from uptimecore.config import Config
from uptimecore.docker_cli import DockerCLI
from uptimecore.incidents import IncidentLog
from uptimecore.monitor import Monitor, Status
from uptimecore.recovery import RecoveryManager

pytestmark = pytest.mark.skipif(os.environ.get("UPTIMECORE_INTEGRATION") != "1",
                                reason="set UPTIMECORE_INTEGRATION=1 with the stack running")


def container_running(name):
    out = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", name],
                         capture_output=True, text=True, check=True).stdout.strip()
    return out == "true"


def test_stopped_container_is_detected_and_restarted(tmp_path):
    config = Config(check_interval=1.0, incident_log=tmp_path / "incidents.jsonl")
    monitor = Monitor(config, RecoveryManager(config, DockerCLI()), IncidentLog(config.incident_log))

    monitor.check_service("app1")
    assert monitor.states["app1"].status == Status.HEALTHY

    subprocess.run(["docker", "stop", "uptimecore-app1"], check=True, capture_output=True)
    assert not container_running("uptimecore-app1")

    monitor.check_service("app1")  # 1st failure
    assert monitor.states["app1"].status == Status.FAILING
    time.sleep(config.check_interval)
    monitor.check_service("app1")  # 2nd failure -> real `docker restart` + verification

    assert monitor.states["app1"].status == Status.HEALTHY
    assert container_running("uptimecore-app1")
    [incident] = [json.loads(l) for l in config.incident_log.read_text().splitlines()]
    assert incident["recovery_outcome"] == "recovered"
    assert incident["recovery_attempts"] == 1
    print("\nreal recovery:", json.dumps(incident, indent=2))
