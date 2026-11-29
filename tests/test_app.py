import importlib.util
from pathlib import Path

import pytest


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("INSTANCE_NAME", "app-test")
    spec = importlib.util.spec_from_file_location("demo_app", Path(__file__).parents[1] / "app" / "app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.app.test_client()


def test_index_returns_instance_name(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.get_json()["instance"] == "app-test"


def test_health_returns_ok(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["status"] == "ok"
    assert body["instance"] == "app-test"
