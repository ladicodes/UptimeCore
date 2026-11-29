import json

from uptimecore.incidents import IncidentLog, iso


def test_append_writes_one_json_object_per_line(tmp_path):
    log = IncidentLog(tmp_path / "nested" / "incidents.jsonl")
    log.append({"service": "app1", "recovery_outcome": "recovered"})
    log.append({"service": "app2", "recovery_outcome": "failed"})
    lines = log.path.read_text().splitlines()
    assert [json.loads(l)["service"] for l in lines] == ["app1", "app2"]


def test_tail_returns_most_recent_and_skips_corrupt_lines(tmp_path):
    path = tmp_path / "incidents.jsonl"
    path.write_text("".join(json.dumps({"n": i}) + "\n" for i in range(5)) + "{not json\n")
    assert [r["n"] for r in IncidentLog(path).tail(3)] == [2, 3, 4]


def test_tail_of_missing_file_is_empty(tmp_path):
    assert IncidentLog(tmp_path / "none.jsonl").tail() == []


def test_iso_timestamps_are_utc():
    assert iso(0) == "1970-01-01T00:00:00.000+00:00"
    assert iso(None) is None


def test_incident_record_has_required_fields(make_monitor, config):
    mon, svc, _ = make_monitor()
    svc.healthy["app1"] = False
    mon.check_service("app1")
    mon.check_service("app1")
    record = json.loads(config.incident_log.read_text().splitlines()[0])
    for field in ("timestamp", "service", "failure_reason", "recovery_action",
                  "recovery_outcome", "recovery_duration_seconds"):
        assert field in record, field
