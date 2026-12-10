from __future__ import annotations

import pytest

from minerlib.innosilicon import (
    InnosiliconClient,
    InnosiliconError,
    _pools_from,
)


def _all_payload() -> dict:
    return {
        "total_hash": {"Hash Rate H": 42.5},
        "chain": [
            {
                "ASC": 0,
                "Temp min": 55,
                "Temp max": 72,
                "Hash Rate H": 14.1,
                "Effective Chips": 100,
            },
            {
                "ASC": 1,
                "Temp min": 56,
                "Temp max": 74,
                "Hash Rate H": 14.2,
                "Effective Chips": 100,
            },
        ],
        "fansSpeed": 80,
        "power": 2100,
        "running_mode": {"level": 2},
        "mac": "AA:BB:CC:DD:EE:02",
        "version": {"fwver": "1.0.2"},
    }


def test_pools_from_dict_and_list_shapes():
    assert [pool["user"] for pool in _pools_from(
        {"pools": [{"url": "stratum+tcp://p:3333", "user": "saeed.001"}]}
    )] == ["saeed.001"]
    assert [pool["user"] for pool in _pools_from(
        {"1": {"Pool": "stratum+tcp://p:3333", "UserName": "one"}}
    )] == ["one"]
    assert _pools_from({"pools": []}) == []


def test_health_reads_get_all(monkeypatch):
    client = InnosiliconClient("192.168.1.91")
    client._all = _all_payload()
    health = client.health()
    assert health["hashrate_ths"] == 42.5
    assert health["power_w"] == 2100
    assert len(health["boards"]) == 2
    assert health["boards"][0]["chip_temp_c"] == 72
    assert health["fans"][0]["rpm"] == 4800
    assert health["fans"][0]["percent"] == 80


def test_apply_pools_writes_three_slots_then_restarts():
    client = InnosiliconClient("192.168.1.91")
    posted: list[tuple[str, dict | None]] = []

    def fake_post(command, payload=None):
        posted.append((command, payload))
        return {"success": True}

    client._post = fake_post
    verifications = iter([False, True])
    client._verify_pools = lambda url, worker, timeout=12.0: next(verifications)

    result = client.apply_pools(
        "stratum+tcp://pool.example.com:3333", "saeed.011", "x"
    )
    assert [entry[0] for entry in posted] == ["updatePools", "restartCgMiner"]
    payload = posted[0][1]
    assert payload["Pool1"] == "stratum+tcp://pool.example.com:3333"
    assert payload["UserName2"] == "saeed.011"
    assert payload["Password3"] == "x"
    assert result["verification"] == "confirmed"


def test_apply_pools_raises_when_verification_fails():
    client = InnosiliconClient("192.168.1.91")
    client._post = lambda command, payload=None: {"success": True}
    client._verify_pools = lambda url, worker, timeout=12.0: False

    with pytest.raises(InnosiliconError) as excinfo:
        client.apply_pools("stratum+tcp://pool.example.com:3333", "saeed.012", "x")
    assert "live pools still differ" in str(excinfo.value)


def test_probe_returns_vendor_record():
    client = InnosiliconClient("192.168.1.91")
    client._all = _all_payload()
    client.read_pools = lambda: [
        {"index": 0, "url": "stratum+tcp://p:3333", "user": "old", "status": "Alive"}
    ]
    client.overview = lambda: {"version": {"type": "T2T"}}

    record = client.probe()
    assert record is not None
    assert record["vendor"] == "innosilicon"
    assert record["model"] == "Innosilicon T2T"
    assert record["mac"] == "AA:BB:CC:DD:EE:02"
    assert record["pools"][0]["user"] == "old"
    assert record["health"]["hashrate_ths"] == 42.5
