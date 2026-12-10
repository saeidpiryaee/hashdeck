from __future__ import annotations

from minerlib.whatsminer_web import WhatsminerWeb


def _pool_form_html(url: str, worker: str, password: str) -> str:
    fields = "".join(
        f'<input name="cbid.pools.default.pool{index}url" value="{url}" />'
        f'<input name="cbid.pools.default.pool{index}user" value="{worker}" />'
        f'<input name="cbid.pools.default.pool{index}pw" value="{password}" />'
        for index in ("1", "2", "3")
    )
    return (
        '<input type="hidden" name="token" value="csrf-token" />'
        '<select name="cbid.pools.default.coin_type">'
        '<option value="BTC" selected="selected">BTC</option>'
        "</select>"
        + fields
    )


def test_parse_pool_form_reads_token_and_coin_type():
    html = _pool_form_html("stratum+tcp://p:3333", "rig.001", "x")
    assert WhatsminerWeb._parse_pool_form(html) == ("csrf-token", "BTC")


def test_form_value_extracts_saved_pool_fields():
    html = _pool_form_html("stratum+tcp://p:3333", "rig.001", "x")
    assert WhatsminerWeb._form_value(html, "pool2url") == "stratum+tcp://p:3333"
    assert WhatsminerWeb._form_value(html, "pool3user") == "rig.001"
    assert WhatsminerWeb._form_value(html, "pool1pw") == "x"
    assert WhatsminerWeb._form_value(html, "missing") is None


def test_apply_pools_skips_restart_when_values_already_match():
    client = WhatsminerWeb("127.0.0.1")
    html = _pool_form_html("stratum+tcp://p:3333", "rig.001", "x")

    class FakeSession:
        def __init__(self):
            self.calls = []

        def post(self, *args, **kwargs):
            self.calls.append("post")

        def get(self, *args, **kwargs):
            self.calls.append("get")

    session = FakeSession()
    client.session = session  # type: ignore[assignment]
    client._login = lambda: None  # type: ignore[method-assign]
    client._load_form = lambda: ("csrf-token", "BTC", html)  # type: ignore[method-assign]

    result = client.apply_pools("stratum+tcp://p:3333", "rig.001", "x")

    assert result["success"] is True
    assert "no restart needed" in result["message"]
    assert session.calls == []
