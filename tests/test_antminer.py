from __future__ import annotations

import pytest

from minerlib.antminer import AntminerClient, AntminerError

from .support import MockAntminer


def _client(mock: MockAntminer) -> AntminerClient:
    client = AntminerClient("127.0.0.1", username="root", password="toor", timeout=3.0)
    client.port = mock.port
    return client


def test_probe_and_apply_preserve_non_pool_settings():
    with MockAntminer(password="root") as mock:
        client = _client(mock)
        record = client.probe()
        assert record is not None
        assert record["vendor"] == "antminer"
        assert record["model"] == "Antminer S19K Pro"
        assert record["control"] is True
        assert record["hostname"] == "ant-one"
        assert record["pools"][0]["url"] == "stratum+tcp://old.example.com:3333"
        assert record["auth"]["password"] == "root"

        before = {key: value for key, value in mock.config.items() if key != "pools"}
        result = client.apply_pools(
            "stratum+tcp://new.example.com:4444",
            "deck-77",
            "poolpass",
        )
        assert result["success"] is True
        assert result["verification"] == "verified"

        expected = {
            "url": "stratum+tcp://new.example.com:4444",
            "user": "deck-77",
            "pass": "poolpass",
        }
        assert mock.config["pools"][0] == expected
        assert mock.config["pools"][1] == expected
        assert mock.config["pools"][2] == expected
        after = {key: value for key, value in mock.config.items() if key != "pools"}
        assert after == before

        # Only pool data is posted, so firmware preserves mode/fan/hashrate keys.
        assert len(mock.set_payloads) == 1
        assert set(mock.set_payloads[0]) == {"pools"}


def test_probe_reports_login_failure_but_identifies_antminer():
    with MockAntminer(password="not-the-default") as mock:
        client = _client(mock)
        record = client.probe()
        assert record is not None
        assert record["vendor"] == "antminer"
        assert record["control"] is False
        assert "login failed" in record["control_error"].lower()


def test_rejected_write_raises():
    with MockAntminer(password="root") as mock:
        mock.reject_write = True
        client = _client(mock)
        with pytest.raises(AntminerError, match="rejected"):
            client.apply_pools("stratum+tcp://new.example.com:3333", "worker")
        assert mock.config["pools"][0]["url"] == "stratum+tcp://old.example.com:3333"
