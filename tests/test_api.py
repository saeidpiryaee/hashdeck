from __future__ import annotations

import socket
import time

import pytest

import app as app_module
from minerlib.antminer import AntminerClient
from minerlib.whatsminer import PERMISSION_MESSAGE, WhatsminerError

from .support import MockAntminer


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


def test_port_in_use_detects_listener():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        assert app_module._port_in_use("127.0.0.1", port) is True
    assert app_module._port_in_use("127.0.0.1", port) is False


def _wait_job(client, job_id: str, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/api/jobs/{job_id}")
        assert response.status_code == 200
        job = response.get_json()
        if job["status"] != "running":
            return job
        time.sleep(0.03)
    raise AssertionError("job did not finish in time")


def test_index_and_health(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"HashDeck" in response.data
    assert client.get("/api/health").get_json()["ok"] is True


def test_quit_requires_json(client):
    response = client.post("/api/quit")
    assert response.status_code == 415
    assert response.get_json()["ok"] is False


def test_quit_stops_the_local_server(client, monkeypatch):
    import threading

    stopped = threading.Event()
    monkeypatch.setattr(app_module, "_stop_process", stopped.set)
    response = client.post("/api/quit", json={})
    assert response.status_code == 200
    assert response.get_json()["ok"] is True
    assert stopped.wait(2), "the shutdown timer never fired"


def test_network_endpoint(client):
    payload = client.get("/api/network").get_json()
    assert isinstance(payload["interfaces"], list)
    assert payload["recommended_cidr"]
    assert payload["max_hosts"] == 4096


def test_scan_job_and_miner_inventory(client, monkeypatch):
    record = {
        "vendor": "antminer",
        "model": "Antminer S19K Pro",
        "firmware": "FD-1.5",
        "hostname": "ant-one",
        "mac": "AA:BB:CC:DD:EE:01",
        "pools": [{"index": 0, "url": "stratum+tcp://p:3333", "user": "rig", "status": "configured"}],
        "control": True,
        "control_error": "",
        "api": "http-digest",
        "ip": "192.168.1.50",
        "online": True,
        "last_seen": time.time(),
        "auth": {"username": "root", "password": "root"},
    }

    def fake_scan(cidr, credentials=None, progress=None, concurrency=64):
        if progress:
            progress(1, 1, [record])
        return [record]

    monkeypatch.setattr(app_module, "scan_network", fake_scan)
    response = client.post("/api/scan", json={"cidr": "192.168.1.0/30"})
    assert response.status_code == 202
    job = _wait_job(client, response.get_json()["job_id"])
    assert job["status"] == "complete"
    assert job["found"] == 1
    assert job["miners"][0]["ip"] == "192.168.1.50"
    assert "auth" not in job["miners"][0]

    inventory = client.get("/api/miners").get_json()
    assert inventory["cidr"] == "192.168.1.0/30"
    assert len(inventory["miners"]) == 1
    assert "auth" not in inventory["miners"][0]
    assert inventory["miners"][0]["pools"][0]["user"] == "rig"


def test_apply_validation_errors(client):
    response = client.post("/api/apply", json={"vendor": "antminer"})
    assert response.status_code == 400
    response = client.post(
        "/api/apply",
        json={
            "vendor": "antminer",
            "ips": ["192.168.1.50"],
            "pool_url": "not a url",
            "worker": "rig",
        },
    )
    assert response.status_code == 400
    assert "Pool URL" in response.get_json()["error"]


def test_apply_job_updates_state(client, monkeypatch):
    with app_module.STATE_LOCK:
        app_module.STATE["miners"] = {
            "192.168.1.50": {
                "vendor": "antminer",
                "model": "Antminer S19K Pro",
                "ip": "192.168.1.50",
                "online": True,
                "control": True,
                "pools": [],
                "auth": {"username": "root", "password": "root"},
            }
        }

    def fake_apply_one(record, vendor, pool_url, worker, pool_password, credentials):
        return {
            "ip": record["ip"],
            "ok": True,
            "message": "Updated",
            "worker": worker,
            "pool_url": pool_url,
        }

    monkeypatch.setattr(app_module, "_apply_one", fake_apply_one)
    response = client.post(
        "/api/apply",
        json={
            "vendor": "antminer",
            "ips": ["192.168.1.50"],
            "pool_url": "pool.example.com:3333",
            "worker": "rig-{last}",
            "worker_start": 1,
            "pool_password": "x",
            "credentials": {"antminer": {"username": "root", "password": "root"}},
        },
    )
    assert response.status_code == 202
    job = _wait_job(client, response.get_json()["job_id"])
    assert job["status"] == "complete"
    assert job["results"][0]["ok"] is True
    assert job["results"][0]["worker"] == "rig-50"

    with app_module.STATE_LOCK:
        miner = app_module.STATE["miners"]["192.168.1.50"]
    assert len(miner["pools"]) == 3
    for index in range(3):
        assert miner["pools"][index]["url"] == "stratum+tcp://pool.example.com:3333"
        assert miner["pools"][index]["user"] == "rig-50"


def test_apply_numbers_workers_from_start_across_all_miners(client, monkeypatch):
    with app_module.STATE_LOCK:
        app_module.STATE["miners"] = {
            "192.168.1.52": {
                "vendor": "antminer",
                "model": "Antminer S19K Pro",
                "ip": "192.168.1.52",
                "online": True,
                "control": True,
                "pools": [],
            },
            "192.168.1.51": {
                "vendor": "antminer",
                "model": "Antminer S19K Pro",
                "ip": "192.168.1.51",
                "online": True,
                "control": True,
                "pools": [],
            },
        }

    def fake_apply_one(record, vendor, pool_url, worker, pool_password, credentials):
        return {"ip": record["ip"], "ok": True, "message": "Updated", "worker": worker}

    monkeypatch.setattr(app_module, "_apply_one", fake_apply_one)
    response = client.post(
        "/api/apply",
        json={
            "vendor": "antminer",
            "ips": ["192.168.1.52", "192.168.1.51"],
            "pool_url": "stratum+tcp://pool.example.com:3333",
            "worker": "saeed.011",
            "pool_password": "x",
        },
    )
    assert response.status_code == 202
    job = _wait_job(client, response.get_json()["job_id"])
    assert job["status"] == "complete"
    workers = {result["ip"]: result["worker"] for result in job["results"]}
    # Targets are ordered by IP, so .011 goes to the lowest address.
    assert workers == {"192.168.1.51": "saeed.011", "192.168.1.52": "saeed.012"}


def test_apply_rejects_duplicate_worker_names(client):
    with app_module.STATE_LOCK:
        app_module.STATE["miners"] = {
            "192.168.1.61": {
                "vendor": "antminer",
                "ip": "192.168.1.61",
                "online": True,
                "control": True,
                "pools": [],
            },
            "192.168.1.62": {
                "vendor": "antminer",
                "ip": "192.168.1.62",
                "online": True,
                "control": True,
                "pools": [],
            },
        }
    response = client.post(
        "/api/apply",
        json={
            "vendor": "antminer",
            "ips": ["192.168.1.61", "192.168.1.62"],
            "pool_url": "stratum+tcp://pool.example.com:3333",
            "worker": "fixed-{vendor}",
            "pool_password": "x",
        },
    )
    assert response.status_code == 400
    assert "used by both" in response.get_json()["error"]


def test_apply_writes_all_three_slots_to_mock_miner(client, monkeypatch):
    with MockAntminer(password="root") as mock:
        def factory(*args, **kwargs):
            instance = AntminerClient(*args, **kwargs)
            instance.port = mock.port
            return instance

        monkeypatch.setattr(app_module, "AntminerClient", factory)
        with app_module.STATE_LOCK:
            app_module.STATE["miners"] = {
                "127.0.0.1": {
                    "vendor": "antminer",
                    "model": "Antminer S19K Pro",
                    "ip": "127.0.0.1",
                    "online": True,
                    "control": True,
                    "pools": [],
                }
            }
        before = {key: value for key, value in mock.config.items() if key != "pools"}
        response = client.post(
            "/api/apply",
            json={
                "vendor": "antminer",
                "ips": ["127.0.0.1"],
                "pool_url": "stratum+tcp://new.example.com:4444",
                "worker": "saeed",
                "worker_start": 11,
                "pool_password": "pw",
                "credentials": {"antminer": {"username": "root", "password": "root"}},
            },
        )
        assert response.status_code == 202
        job = _wait_job(client, response.get_json()["job_id"])
        assert job["status"] == "complete"
        assert job["results"][0]["ok"] is True
        assert job["results"][0]["worker"] == "saeed.011"

        expected = {
            "url": "stratum+tcp://new.example.com:4444",
            "user": "saeed.011",
            "pass": "pw",
        }
        assert mock.config["pools"][0] == expected
        assert mock.config["pools"][1] == expected
        assert mock.config["pools"][2] == expected
        after = {key: value for key, value in mock.config.items() if key != "pools"}
        assert after == before
        with app_module.STATE_LOCK:
            pools = app_module.STATE["miners"]["127.0.0.1"]["pools"]
        assert [pool["user"] for pool in pools] == ["saeed.011"] * 3


def test_whatsminer_apply_uses_web_ui_when_api_writes_are_disabled(client, monkeypatch):
    record = {
        "ip": "192.168.1.70",
        "vendor": "whatsminer",
        "online": True,
        "control": True,
        "apis": {"v2": True, "v3": True},
        "pools": [],
    }
    credentials = {"whatsminer": {"account": "admin", "password": "admin"}}

    class DeniedClient:
        def __init__(self, *args, **kwargs):
            pass

        def apply_pools(self, *args, **kwargs):
            raise WhatsminerError(PERMISSION_MESSAGE)

    web_calls = []

    class FakeWeb:
        def __init__(self, ip, **kwargs):
            self.ip = ip

        def apply_pools(self, pool_url, worker, pool_password):
            web_calls.append((self.ip, pool_url, worker, pool_password))
            return {"success": True}

    monkeypatch.setattr(app_module, "WhatsminerV3", DeniedClient)
    monkeypatch.setattr(app_module, "WhatsminerV2", DeniedClient)
    monkeypatch.setattr(app_module, "WhatsminerWeb", FakeWeb)
    monkeypatch.setattr(app_module, "_whatsminer_pools_confirmed", lambda *args, **kwargs: True)

    result = app_module._apply_one(
        record,
        "whatsminer",
        "stratum+tcp://pool.example.com:3333",
        "saeed.011",
        "x",
        credentials,
    )
    assert result["ok"] is True
    assert result["api"] == "web"
    assert result["verification"] == "confirmed"
    assert web_calls == [("192.168.1.70", "stratum+tcp://pool.example.com:3333", "saeed.011", "x")]


def test_whatsminer_silent_noop_also_uses_web_ui(client, monkeypatch):
    record = {
        "ip": "192.168.1.72",
        "vendor": "whatsminer",
        "online": True,
        "control": True,
        "apis": {"v2": True, "v3": True},
        "pools": [],
    }
    credentials = {"whatsminer": {"account": "admin", "password": "admin"}}

    class NoOpClient:
        def __init__(self, *args, **kwargs):
            pass

        def apply_pools(self, *args, **kwargs):
            raise WhatsminerError(
                "The miner accepted the write but still reports different pools."
            )

    web_calls = []

    class FakeWeb:
        def __init__(self, ip, **kwargs):
            self.ip = ip

        def apply_pools(self, pool_url, worker, pool_password):
            web_calls.append((self.ip, worker))
            return {"success": True}

    monkeypatch.setattr(app_module, "WhatsminerV3", NoOpClient)
    monkeypatch.setattr(app_module, "WhatsminerV2", NoOpClient)
    monkeypatch.setattr(app_module, "WhatsminerWeb", FakeWeb)
    monkeypatch.setattr(app_module, "_whatsminer_pools_confirmed", lambda *args, **kwargs: True)

    result = app_module._apply_one(
        record,
        "whatsminer",
        "stratum+tcp://pool.example.com:3333",
        "saeed.012",
        "x",
        credentials,
    )
    assert result["ok"] is True
    assert result["api"] == "web"
    assert web_calls == [("192.168.1.72", "saeed.012")]


def test_whatsminer_apply_reports_web_fallback_failure(client, monkeypatch):
    record = {
        "ip": "192.168.1.71",
        "vendor": "whatsminer",
        "online": True,
        "control": True,
        "apis": {"v2": True, "v3": True},
        "pools": [],
    }
    credentials = {"whatsminer": {"account": "admin", "password": "admin"}}

    class DeniedClient:
        def __init__(self, *args, **kwargs):
            pass

        def apply_pools(self, *args, **kwargs):
            raise WhatsminerError(PERMISSION_MESSAGE)

    class FailingWeb:
        def __init__(self, *args, **kwargs):
            pass

        def apply_pools(self, *args, **kwargs):
            raise WhatsminerError("web login failed")

    monkeypatch.setattr(app_module, "WhatsminerV3", DeniedClient)
    monkeypatch.setattr(app_module, "WhatsminerV2", DeniedClient)
    monkeypatch.setattr(app_module, "WhatsminerWeb", FailingWeb)

    with pytest.raises(WhatsminerError) as excinfo:
        app_module._apply_one(
            record,
            "whatsminer",
            "stratum+tcp://pool.example.com:3333",
            "saeed.011",
            "x",
            credentials,
        )
    assert "Web-UI fallback also failed" in str(excinfo.value)


def test_export_omits_credentials(client):
    with app_module.STATE_LOCK:
        app_module.STATE["miners"] = {
            "192.168.1.60": {
                "vendor": "whatsminer",
                "ip": "192.168.1.60",
                "online": True,
                "control": True,
                "pools": [{"url": "stratum+tcp://p:3333", "user": "u", "password": "secret"}],
                "auth": {"password": "secret"},
            }
        }
    payload = client.get("/api/export").get_json()
    miner = payload["miners"][0]
    assert "auth" not in miner
    assert "password" not in miner["pools"][0]
