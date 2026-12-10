from __future__ import annotations

import pytest

from minerlib.whatsminer import PERMISSION_MESSAGE, WhatsminerError, WhatsminerV2, WhatsminerV3

from .support import MockWhatsminerV2, MockWhatsminerV3


def test_whatsminer_v2_probe_and_encrypted_write():
    with MockWhatsminerV2(password="admin") as mock:
        client = WhatsminerV2("127.0.0.1", password="admin", timeout=3.0, port=mock.port)
        record = client.probe()
        assert record is not None
        assert record["vendor"] == "whatsminer"
        assert record["model"] == "Whatsminer M50 VK30"
        assert record["hostname"] == "wm-one"
        assert record["api"] == "v2"
        assert record["hashrate_ths"] == 102.0
        assert record["pools"][0]["user"] == "old.worker"

        result = client.apply_pools(
            "stratum+tcp://new.example.com:3333",
            "wm-77",
            "x",
        )
        assert result["success"] is True
        assert mock.token_requests >= 1
        assert mock.write_params is not None
        assert mock.write_params["cmd"] == "update_pools"
        for slot in ("1", "2", "3"):
            assert mock.write_params[f"pool{slot}"] == "stratum+tcp://new.example.com:3333"
            assert mock.write_params[f"worker{slot}"] == "wm-77"
            assert mock.write_params[f"passwd{slot}"] == "x"


def test_whatsminer_v2_permission_error_is_clear():
    with MockWhatsminerV2(password="admin", deny_write=True) as mock:
        client = WhatsminerV2("127.0.0.1", password="admin", timeout=3.0, port=mock.port)
        with pytest.raises(WhatsminerError) as excinfo:
            client.apply_pools("stratum+tcp://new.example.com:3333", "wm-{last}")
        assert PERMISSION_MESSAGE in str(excinfo.value)


def test_whatsminer_v2_silent_noop_is_not_reported_as_success():
    """A code-0 write that does not change the live pools must fail."""

    with MockWhatsminerV2(password="admin", apply_write=False) as mock:
        client = WhatsminerV2("127.0.0.1", password="admin", timeout=3.0, port=mock.port)
        with pytest.raises(WhatsminerError) as excinfo:
            client.apply_pools(
                "stratum+tcp://new.example.com:3333",
                "wm-77",
                verify_timeout=0.5,
            )
        assert "still reports different pools" in str(excinfo.value)
        assert mock.write_params is not None


def test_whatsminer_v3_probe_and_encrypted_write():
    with MockWhatsminerV3(password="admin", account="admin") as mock:
        client = WhatsminerV3(
            "127.0.0.1",
            account="admin",
            password="admin",
            timeout=3.0,
            port=mock.port,
        )
        record = client.probe()
        assert record is not None
        assert record["vendor"] == "whatsminer"
        assert record["model"] == "Whatsminer M50 VK30"
        assert record["hostname"] == "wm-v3"
        assert record["api"] == "v3"
        assert record["pools"][0]["user"] == "old.worker"
        assert record["hashrate_ths"] == 102.5

        result = client.apply_pools(
            "stratum+tcp://new.example.com:3333",
            "wm-77",
            "x",
        )
        assert result["success"] is True
        assert mock.write_params == [
            {"pool": "stratum+tcp://new.example.com:3333", "worker": "wm-77", "passwd": "x"},
            {"pool": "stratum+tcp://new.example.com:3333", "worker": "wm-77", "passwd": "x"},
            {"pool": "stratum+tcp://new.example.com:3333", "worker": "wm-77", "passwd": "x"},
        ]


def test_whatsminer_v3_permission_error_is_clear():
    with MockWhatsminerV3(password="admin", account="admin", deny_write=True) as mock:
        client = WhatsminerV3(
            "127.0.0.1",
            account="admin",
            password="admin",
            timeout=3.0,
            port=mock.port,
        )
        with pytest.raises(WhatsminerError) as excinfo:
            client.apply_pools("stratum+tcp://new.example.com:3333", "wm-{last}")
        assert PERMISSION_MESSAGE in str(excinfo.value)


def test_whatsminer_v3_silent_noop_is_not_reported_as_success():
    """API v3 can answer code 0 without applying the pools."""

    with MockWhatsminerV3(password="admin", account="admin", apply_write=False) as mock:
        client = WhatsminerV3(
            "127.0.0.1",
            account="admin",
            password="admin",
            timeout=3.0,
            port=mock.port,
        )
        with pytest.raises(WhatsminerError) as excinfo:
            client.apply_pools(
                "stratum+tcp://new.example.com:3333",
                "wm-77",
                verify_timeout=0.5,
            )
        assert "still reports different pools" in str(excinfo.value)
        assert mock.write_params is not None

