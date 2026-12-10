from __future__ import annotations

import pytest

from minerlib import avalon
from minerlib.avalon import AvalonClient, AvalonError, _as_map, _chip_temperatures, _pools_from


def test_pipe_sections_are_normalised():
    payload = [
        {"_type": "STATUS", "STATUS": "S", "Msg": "1 Pool(s)"},
        {
            "_type": "POOL",
            "POOL": "0",
            "URL": "stratum+tcp://pool.example.com:3333",
            "User": "saeed.001",
            "Status": "Alive",
            "Stratum Active": "true",
        },
        {"_type": "POOL", "POOL": "1", "URL": "", "User": ""},
    ]
    mapped = _as_map(payload)
    assert mapped["STATUS"]["Msg"] == "1 Pool(s)"
    pools = _pools_from(mapped)
    assert len(pools) == 1
    assert pools[0]["url"] == "stratum+tcp://pool.example.com:3333"
    assert pools[0]["user"] == "saeed.001"
    assert pools[0]["active"] is True


def test_chip_temperatures_ignore_junk():
    assert _chip_temperatures("45-47-49") == [45.0, 47.0, 49.0]
    assert _chip_temperatures("0, 200, 68") == [68.0]
    assert _chip_temperatures("n/a") == []
    assert _chip_temperatures(None) == []


def test_health_builds_boards_fans_and_alerts():
    client = AvalonClient("192.168.1.90")

    def fake_summary():
        return {"MHS av": 95_000_000.0, "Elapsed": 7200}

    def fake_estats():
        return [
            {
                "ID": "Avalon",
                "PVT_T0": "70-72-74",
                "TAvg": 61,
                "GHSavg": 31_500,
                "Power": 3200,
                "Fan1": 4200,
                "Fan2": 4300,
                "Chip Count": 120,
            },
            {
                "ID": "Avalon",
                "PVT_T0": "71-73-75",
                "TAvg": 62,
                "GHSavg": 32_000,
                "Power": 3200,
                "Fan1": 4250,
                "Chip Count": 120,
            },
        ]

    client.summary = fake_summary
    client.estats = fake_estats

    health = client.health()
    assert health["hashrate_ths"] == 95.0
    assert health["power_w"] == 3200
    assert health["max_temp_c"] == 75.0
    assert len(health["boards"]) == 2
    assert len(health["fans"]) == 3
    assert health["status"] in {"ok", "warn"}


def test_apply_pools_uses_rest_and_verifies():
    client = AvalonClient("192.168.1.90")
    written: list[tuple[int, str, str, str]] = []
    reboot: list[bool] = []

    client._rest_setpool = lambda slot, url, worker, password: written.append(
        (slot, url, worker, password)
    )
    client._verify_saved = lambda url, worker, timeout=8.0: True
    client._reboot = lambda rest: reboot.append(rest)

    result = client.apply_pools(
        "stratum+tcp://pool.example.com:3333", "saeed.001", "x"
    )
    assert [entry[0] for entry in written] == [0, 1, 2]
    assert written[0] == (0, "stratum+tcp://pool.example.com:3333", "saeed.001", "x")
    assert reboot == [True]
    assert result["api"] == "rest"
    assert result["verification"] == "confirmed"


def test_apply_pools_falls_back_to_legacy_api():
    client = AvalonClient("192.168.1.90")
    legacy: list[tuple[int, str, str, str]] = []
    reboot: list[bool] = []

    def denied(slot, url, worker, password):
        raise AvalonError("HTTPS disabled")

    client._rest_setpool = denied
    client._legacy_setpool = lambda slot, url, worker, password: legacy.append(
        (slot, url, worker, password)
    )
    client._verify_saved = lambda url, worker, timeout=8.0: True
    client._reboot = lambda rest: reboot.append(rest)

    result = client.apply_pools(
        "stratum+tcp://pool.example.com:3333", "saeed.002", "x"
    )
    assert [entry[0] for entry in legacy] == [0, 1, 2]
    assert reboot == [False]
    assert result["api"] == "cgminer"


def test_apply_pools_refuses_silent_noop():
    client = AvalonClient("192.168.1.90")
    client._rest_setpool = lambda *args: None
    client._verify_saved = lambda url, worker, timeout=8.0: False
    client._reboot = lambda rest: None

    with pytest.raises(AvalonError) as excinfo:
        client.apply_pools("stratum+tcp://pool.example.com:3333", "saeed.003", "x")
    assert "saved pools still differ" in str(excinfo.value)


def test_probe_detects_avalon_markers(monkeypatch):
    client = AvalonClient("192.168.1.90")
    client.version = lambda: {"PROD": "AvalonMiner 1246", "LVERSION": "20230101"}
    client.read_pools = lambda: [
        {"index": 0, "url": "stratum+tcp://p:3333", "user": "old", "status": "Alive"}
    ]
    client.health = lambda: {
        "hashrate_ths": 90.0,
        "max_temp_c": 70.0,
        "boards": [],
        "fans": [],
    }

    record = client.probe()
    assert record is not None
    assert record["vendor"] == "avalon"
    assert record["model"] == "AvalonMiner 1246"
    assert record["firmware"] == "20230101"
    assert record["pools"][0]["user"] == "old"


def test_probe_ignores_non_avalon_cgminer():
    client = AvalonClient("192.168.1.90")
    client.version = lambda: {"Type": "Antminer S19K Pro"}
    assert client.probe() is None
