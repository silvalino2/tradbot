from fastapi.testclient import TestClient

from victor_bot.api.app import app

client = TestClient(app)


def test_health_and_controls():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    r = client.get("/status")
    assert r.status_code == 200
    assert "risk_state" in r.json()

    r = client.post("/pause")
    assert r.status_code == 200
    assert r.json()["paused"] is True

    r = client.post("/resume")
    assert r.status_code == 200
    assert r.json()["paused"] is False
