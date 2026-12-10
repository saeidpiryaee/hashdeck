from __future__ import annotations

from minerlib import scan as scan_module
from minerlib.antminer import AntminerClient
from minerlib.scan import _looks_like_antminer_page, _probe_antminer_cgminer, probe_ip

from .support import MockAntminer, MockAntminerCgminer


def test_generic_auth_titles_still_allow_antminer_probe():
    assert _looks_like_antminer_page("401 - Unauthorized")
    assert _looks_like_antminer_page("403 Forbidden")
    assert _looks_like_antminer_page("Login")
    assert _looks_like_antminer_page("")
    assert _looks_like_antminer_page("AntMiner S19K Pro")
    assert not _looks_like_antminer_page("Router configuration")
    assert not _looks_like_antminer_page("Printer status page")


def test_probe_finds_antminer_behind_generic_401_title(monkeypatch):
    with MockAntminer(password="root", public_title="401 - Unauthorized") as mock:
        def fake_probe(ip, credentials):
            client = AntminerClient(ip, username="root", password="root", timeout=3.0)
            client.port = mock.port
            return client.probe()

        monkeypatch.setattr(scan_module, "_open_ports", lambda ip, timeout: [80])
        monkeypatch.setattr(scan_module, "_http_title", lambda ip, timeout=2.0: "401 - Unauthorized")
        monkeypatch.setattr(scan_module, "_probe_antminer", fake_probe)

        record = probe_ip("127.0.0.1", {})
        assert record is not None
        assert record["vendor"] == "antminer"
        assert record["model"] == "Antminer S19K Pro"
        assert record["control"] is True
        assert record["pools"]
        assert record["pools"][0]["url"] == "stratum+tcp://old.example.com:3333"


def test_cgminer_fallback_identifies_antminer(monkeypatch):
    with MockAntminerCgminer() as mock:
        monkeypatch.setattr(scan_module, "PORT_WM_V2", mock.port)
        record = _probe_antminer_cgminer("127.0.0.1", "401 - Unauthorized")
        assert record is not None
        assert record["vendor"] == "antminer"
        assert record["model"] == "Antminer S19k Pro"
        assert record["control"] is False
        assert record["api"] == "cgminer"
        assert [pool["user"] for pool in record["pools"]] == ["old.worker"] * 3


def test_cgminer_fallback_ignores_other_devices(monkeypatch):
    with MockAntminerCgminer(model="Router") as mock:
        monkeypatch.setattr(scan_module, "PORT_WM_V2", mock.port)
        assert _probe_antminer_cgminer("127.0.0.1", "Router") is None
