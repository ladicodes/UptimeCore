from rich.console import Console

from tests.conftest import FakeDocker

from uptimecore.dashboard import render
from uptimecore.metrics import ContainerMetrics, HostMetrics


def test_dashboard_renders_all_sections(make_monitor, config):
    mon, svc, _ = make_monitor()
    mon.recovery.docker = FakeDocker(on_restart=lambda c: svc.healthy.__setitem__("app1", True))
    svc.healthy["app1"] = False
    mon.check_service("app1")
    mon.check_service("app1")
    mon.check_service("app2")
    met = {
        "host": HostMetrics("host: Darwin 25.5.0 (arm64)", 12.0, 95.0, 15.2, 16.0, 40.0, "/", 3600.0),
        "containers": {"uptimecore-app1": ContainerMetrics("uptimecore-app1", 0.2, 1.1, "40MiB / 3.8GiB")},
        "container_error": None,
        "warnings": ["Host memory 95% >= 90%"],
    }
    console = Console(record=True, width=160)
    console.print(render(mon.snapshot(), met, config))
    out = console.export_text()
    for expected in ("app1", "app2", "HEALTHY", "host: Darwin", "container: uptimecore-app1",
                     "Incidents detected: 1", "Successful recoveries: 1", "WARNINGS",
                     "Host memory 95%", "recovered"):
        assert expected in out, expected


def test_dashboard_tolerates_incomplete_log_records(make_monitor, config):
    # A valid-JSON line missing fields (e.g. hand-edited) must not crash rendering.
    config.incident_log.write_text('{"service": "app1"}\n{"detected_at": "not-a-date"}\n')
    mon, _, _ = make_monitor()
    met = {"host": None, "containers": {}, "container_error": "docker CLI not found", "warnings": []}
    console = Console(record=True, width=160)
    console.print(render(mon.snapshot(), met, config))
    assert "app1" in console.export_text()
