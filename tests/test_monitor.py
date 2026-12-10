from __future__ import annotations

import time

import pytest

import app as app_module


@pytest.fixture()
def client():
    app_module.app.config.update(TESTING=True)
    with app_module.app.test_client() as test_client:
        with app_module.STATE_LOCK:
            app_module.STATE["miners"] = {}
            app_module.STATE["last_scan"] = None
            app_module.STATE["cidr"] = None
            app_module.STATE["scan_job"] = None
        with app_module.JOBS_LOCK:
            app_module.JOBS.clear()
        yield test_client


def _miner(ip: str, vendor: str = "antminer") -> dict:
    return {
        "ip": ip,
        "vendor": vendor,
        "model": f"{vendor} test",
        "online": True,
        "control": True,
        "pools": [],
    }


def test_credentials_defaults_cover_all_brands():
    credentials = app_module._credentials({})
    assert set(credentials) == {"antminer", "whatsminer", "avalon", "innosilicon"}
    assert credentials["avalon"] == {"username": "admin", "password": "admin"}
    assert credentials["innosilicon"] == {"username": "admin", "password": "admin"}


def test_monitor_updates_health_and_reports_errors(client, monkeypatch):
    with app_module.STATE_LOCK:
        app_module.STATE["miners"] = {
            "192.168.1.101": _miner("192.168.1.101", "antminer"),
            "192.168.1.102": _miner("192.168.1.102", "whatsminer"),
        }

    def fake_health(record, credentials):
        if record["ip"].endswith("102"):
            raise RuntimeError("no answer")
        return {
            "hashrate_ths": 88.0,
            "max_temp_c": 67.5,
            "boards": [],
            "fans": [],
            "status": "ok",
            "updated_at": time.time(),
        }

    monkeypatch.setattr(app_module, "_health_for", fake_health)
    response = client.post(
        "/api/monitor",
        json={"ips": ["192.168.1.101", "192.168.1.102"]},
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert [miner["ip"] for miner in payload["miners"]] == ["192.168.1.101"]
    assert payload["miners"][0]["health"]["hashrate_ths"] == 88.0
    assert payload["errors"][0]["ip"] == "192.168.1.102"

    with app_module.STATE_LOCK:
        assert app_module.STATE["miners"]["192.168.1.101"]["hashrate_ths"] == 88.0
        assert app_module.STATE["miners"]["192.168.1.102"]["health_error"]


def test_monitor_validates_input(client):
    assert client.post("/api/monitor", json={}).status_code == 400
    assert client.post("/api/monitor", json={"ips": []}).status_code == 400
    with app_module.STATE_LOCK:
        app_module.STATE["miners"] = {}
    assert client.post("/api/monitor", json={"ips": ["192.168.1.5"]}).status_code == 400


def test_apply_one_avalon_uses_client(monkeypatch):
    record = _miner("192.168.1.110", "avalon")
    calls = []

    class FakeClient:
        def __init__(self, ip, **kwargs):
            self.ip = ip

        def apply_pools(self, pool_url, worker, pool_password):
            calls.append((self.ip, pool_url, worker, pool_password))
            return {
                "message": "Pools saved",
                "verification": "confirmed",
                "api": "rest",
            }

    monkeypatch.setattr(app_module, "AvalonClient", FakeClient)
    result = app_module._apply_one(
        record,
        "avalon",
        "stratum+tcp://pool.example.com:3333",
        "saeed.011",
        "x",
        {"avalon": {"username": "admin", "password": "admin"}},
    )
    assert result["ok"] is True
    assert result["api"] == "rest"
    assert calls == [
        ("192.168.1.110", "stratum+tcp://pool.example.com:3333", "saeed.011", "x")
    ]


def test_apply_one_innosilicon_uses_client(monkeypatch):
    record = _miner("192.168.1.111", "innosilicon")
    calls = []

    class FakeClient:
        def __init__(self, ip, **kwargs):
            self.ip = ip

        def apply_pools(self, pool_url, worker, pool_password):
            calls.append((self.ip, worker))
            return {
                "message": "Pool update confirmed",
                "verification": "confirmed",
                "api": "web",
            }

    monkeypatch.setattr(app_module, "InnosiliconClient", FakeClient)
    result = app_module._apply_one(
        record,
        "innosilicon",
        "stratum+tcp://pool.example.com:3333",
        "saeed.012",
        "x",
        {"innosilicon": {"username": "admin", "password": "admin"}},
    )
    assert result["ok"] is True
    assert result["api"] == "web"
    assert calls == [("192.168.1.111", "saeed.012")]
