from __future__ import annotations

from minerlib.common import (
    format_numbered_worker,
    normalise_pool_url,
    parse_worker_spec,
    plan_worker_names,
    public_miner,
    render_worker,
    validate_pool_password,
    validate_worker,
)
from minerlib.crypto import md5_crypt
from minerlib.scan import recommended_cidr


def test_md5_crypt_matches_openssl_vectors():
    assert md5_crypt("password", "saltsalt") == "$1$saltsalt$qjXMvbEw8oaL.CzflDtaK/"
    assert md5_crypt("admin", "testsalt") == "$1$testsalt$j4i0Mb/LimdiOxmWrFzIr1"
    assert md5_crypt("password", "$1$saltsalt$") == "$1$saltsalt$qjXMvbEw8oaL.CzflDtaK/"


def test_pool_url_normalisation():
    assert normalise_pool_url("pool.example.com:3333") == "stratum+tcp://pool.example.com:3333"
    assert (
        normalise_pool_url("stratum+ssl://pool.example.com:443")
        == "stratum+ssl://pool.example.com:443"
    )
    assert normalise_pool_url("  stratum+tcp://pool.example.com:3333  ") == (
        "stratum+tcp://pool.example.com:3333"
    )


def test_pool_url_validation_rejects_bad_values():
    for value in ("", "pool.example.com", "stratum+tcp://", "http://pool.example.com:80"):
        try:
            normalise_pool_url(value)
        except ValueError:
            continue
        raise AssertionError(f"accepted invalid pool URL: {value!r}")


def test_worker_template_rendering():
    record = {"ip": "192.168.1.77", "model": "Antminer S19K Pro", "vendor": "antminer"}
    assert render_worker("rig-{last}", record) == "rig-77"
    assert render_worker("{model}-{octet3}-{index}", record, 4) == "s19k-pro-1-4"
    assert render_worker("fleet-{vendor}-{ip}", record) == "fleet-antminer-192.168.1.77"
    assert render_worker("literal", record) == "literal"


def test_worker_validation():
    assert validate_worker("rig-{last}") == "rig-{last}"
    assert validate_worker("literal-name") == "literal-name"
    for value in ("", "has space", "bad/token", "bad-{token}"):
        try:
            validate_worker(value)
        except ValueError:
            continue
        raise AssertionError(f"accepted invalid worker: {value!r}")


def test_worker_spec_parsing_and_numbering():
    assert parse_worker_spec("saeed", 1) == ("saeed", 1, False)
    assert parse_worker_spec("saeed.011", 1) == ("saeed", 11, False)
    assert parse_worker_spec("fleet-{last}", 7) == ("fleet-{last}", 7, True)
    assert format_numbered_worker("saeed", 11) == "saeed.011"
    assert format_numbered_worker("saeed", 1000) == "saeed.1000"


def test_plan_worker_names_assigns_unique_sequential_names():
    records = [
        {"ip": "192.168.1.22", "model": "Antminer S19K Pro", "vendor": "antminer"},
        {"ip": "192.168.1.21", "model": "Antminer S19K Pro", "vendor": "antminer"},
        {"ip": "192.168.1.23", "model": "Antminer S19K Pro", "vendor": "antminer"},
    ]
    names = plan_worker_names("saeed", records, 11)
    assert names == {
        "192.168.1.22": "saeed.011",
        "192.168.1.21": "saeed.012",
        "192.168.1.23": "saeed.013",
    }
    # A number in the worker name itself is the starting point.
    assert plan_worker_names("farm.021", records, 1)["192.168.1.21"] == "farm.022"


def test_plan_worker_names_uses_templates_and_rejects_collisions():
    records = [
        {"ip": "192.168.1.21", "model": "Antminer S19K Pro", "vendor": "antminer"},
        {"ip": "192.168.1.22", "model": "Antminer S19K Pro", "vendor": "antminer"},
    ]
    assert plan_worker_names("rig-{last}", records, 5) == {
        "192.168.1.21": "rig-21",
        "192.168.1.22": "rig-22",
    }
    try:
        plan_worker_names("rig-{vendor}", records, 1)
    except ValueError as exc:
        assert "used by both" in str(exc)
    else:
        raise AssertionError("accepted colliding worker names")


def test_pool_password_validation():
    assert validate_pool_password("x") == "x"
    assert validate_pool_password("") == ""
    for value in ("bad\nline", "x" * 129):
        try:
            validate_pool_password(value)
        except ValueError:
            continue
        raise AssertionError("accepted invalid pool password")


def test_public_miner_strips_credentials():
    record = {
        "ip": "192.168.1.10",
        "auth": {"username": "root", "password": "root"},
        "pools": [{"url": "stratum+tcp://p:3333", "user": "u", "password": "secret"}],
    }
    public = public_miner(record)
    assert "auth" not in public
    assert "password" not in public["pools"][0]
    assert "auth" in record


def test_recommended_cidr_prefers_physical_lan(monkeypatch):
    monkeypatch.setattr(
        "minerlib.scan._run_ip",
        lambda args: "1.1.1.1 via 172.18.0.1 dev xray_tun src 172.18.0.1",
    )
    interfaces = [
        {
            "name": "wlan0",
            "ip": "192.168.1.20",
            "prefix": 24,
            "netmask": "255.255.255.0",
            "cidr": "192.168.1.0/24",
            "usable": 254,
        },
        {
            "name": "xray_tun",
            "ip": "172.18.0.1",
            "prefix": 30,
            "netmask": "255.255.255.252",
            "cidr": "172.18.0.0/30",
            "usable": 2,
        },
    ]
    assert recommended_cidr(interfaces) == "192.168.1.0/24"


def test_recommended_cidr_falls_back(monkeypatch):
    monkeypatch.setattr("minerlib.scan._run_ip", lambda args: "")
    assert recommended_cidr([]) == "192.168.1.0/24"
    assert (
        recommended_cidr(
            [
                {
                    "name": "lo",
                    "ip": "127.0.0.1",
                    "prefix": 8,
                    "netmask": "255.0.0.0",
                    "cidr": "127.0.0.0/8",
                    "usable": 2,
                }
            ]
        )
        == "127.0.0.0/8"
    )
