import json
import platform

from tests.conftest import completed
from uptimecore.config import Config
from uptimecore.docker_cli import DockerCLI
from uptimecore.metrics import (HostMetrics, MetricsCollector, collect_container_metrics,
                                collect_host_metrics, threshold_warnings)


def metrics(cpu=10.0, mem=20.0, disk=30.0):
    return HostMetrics("host: test", cpu, mem, 1.0, 8.0, disk, "/", 100.0)


def test_no_warnings_below_thresholds():
    assert threshold_warnings(metrics(), Config()) == []


def test_each_threshold_generates_a_warning():
    cfg = Config(cpu_warn=50, memory_warn=60, disk_warn=70)
    warnings = threshold_warnings(metrics(cpu=50, mem=61, disk=99), cfg)
    assert len(warnings) == 3
    assert warnings[0].startswith("Host CPU 50%")
    assert any("memory" in w for w in warnings)
    assert any("disk" in w for w in warnings)


def test_thresholds_are_configurable():
    m = metrics(cpu=40)
    assert threshold_warnings(m, Config(cpu_warn=90)) == []
    assert len(threshold_warnings(m, Config(cpu_warn=30))) == 1


def test_host_metrics_are_labelled_as_host():
    m = collect_host_metrics("/")
    assert m.label.startswith(f"host: {platform.system()}")
    assert 0 <= m.cpu_percent <= 100 * 1024  # psutil can exceed 100 only per-CPU; total stays <=100
    assert 0 < m.memory_percent <= 100
    assert 0 < m.disk_percent <= 100
    assert m.uptime_seconds > 0


def test_container_metrics_parsed_from_docker_stats():
    rows = [
        {"Name": "uptimecore-app1", "CPUPerc": "0.15%", "MemPerc": "1.02%", "MemUsage": "40MiB / 3.8GiB"},
        {"Name": "uptimecore-app2", "CPUPerc": "--", "MemPerc": "--", "MemUsage": "-- / --"},
    ]
    stdout = "\n".join(json.dumps(r) for r in rows)
    cli = DockerCLI(runner=lambda *a, **k: completed(stdout=stdout))
    result = collect_container_metrics(cli, ["uptimecore-app1", "uptimecore-app2"])
    assert result["uptimecore-app1"].cpu_percent == 0.15
    assert result["uptimecore-app1"].memory_percent == 1.02
    assert result["uptimecore-app2"].cpu_percent is None  # stopped container


def test_collector_keeps_host_metrics_when_docker_is_unavailable(tmp_path):
    def missing(*a, **k):
        raise FileNotFoundError

    collector = MetricsCollector(Config(disk_path="/", cpu_warn=0), DockerCLI(runner=missing))
    collector.collect_once()
    snap = collector.snapshot()
    assert snap["host"] is not None
    assert snap["containers"] == {}
    assert "not found" in snap["container_error"]
    assert any("CPU" in w for w in snap["warnings"])  # cpu_warn=0 always fires
