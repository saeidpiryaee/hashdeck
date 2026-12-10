"""Whatsminer LuCI web-UI pool writer.

Some Whatsminer firmware ships with the API write switch disabled, so
``set.miner.pools`` / ``update_pools`` answer ``Code 45`` / ``code -4`` while
reads still work.  The stock LuCI web UI can change the same three pools, and
that path is available whenever the browser GUI is.  This module logs in with
the Whatsminer account/password, saves the pool form, and asks the miner to
restart mining so the saved config becomes active.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin

import requests
import urllib3

from .whatsminer import WhatsminerError

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

POOL_PATH = "/cgi-bin/luci/admin/network/btminer"
RESTART_PATH = "/cgi-bin/luci/admin/status/btminerstatus/restart"
_LOGIN_PATH = "/cgi-bin/luci"
_HOME_PATH = "/cgi-bin/luci/"


class WhatsminerWeb:
    """Change pools through the miner's own LuCI pages."""

    def __init__(
        self,
        ip: str,
        account: str = "admin",
        password: str = "admin",
        timeout: float = 10.0,
    ) -> None:
        self.ip = ip
        self.account = account or "admin"
        self.password = password or "admin"
        self.timeout = timeout
        self.base = f"https://{ip}"
        self.session = requests.Session()
        self.session.verify = False

    # -- helpers ---------------------------------------------------------

    def _login(self) -> None:
        candidates = [self.account]
        if self.account != "admin":
            candidates.append("admin")
        last_error = ""
        for username in candidates:
            self.session.cookies.clear()
            try:
                response = self.session.post(
                    urljoin(self.base, _LOGIN_PATH),
                    data={"luci_username": username, "luci_password": self.password},
                    timeout=self.timeout,
                    allow_redirects=False,
                )
            except (requests.RequestException, OSError) as exc:
                raise WhatsminerError(
                    f"Could not reach the Whatsminer web UI at {self.base}: {exc}"
                ) from exc
            if response.is_redirect or "sysauth" in self.session.cookies:
                # Confirm the session is really authenticated.
                home = self.session.get(
                    urljoin(self.base, _HOME_PATH),
                    timeout=self.timeout,
                    allow_redirects=True,
                )
                if home.status_code == 200 and 'name="luci_password"' not in home.text:
                    self.account = username
                    return
                last_error = "the miner rejected the session"
            else:
                last_error = f"HTTP {response.status_code}"
        raise WhatsminerError(
            "Whatsminer web-UI login failed. Check the admin password, or enable "
            f"API write access in WhatsminerTool. ({last_error})"
        )

    @staticmethod
    def _parse_pool_form(html: str) -> tuple[str, str]:
        token_match = re.search(r'name="token"\s+value="([^"]+)"', html)
        if not token_match:
            raise WhatsminerError(
                "Whatsminer web UI did not return a pool form. The firmware may use a different page."
            )
        coin = "BTC"
        select = re.search(
            r'<select[^>]*name="cbid\.pools\.default\.coin_type".*?</select>',
            html,
            re.S | re.I,
        )
        if select:
            option = re.search(r'<option[^>]*\bselected="selected"[^>]*>', select.group(0), re.I)
            if option:
                value = re.search(r'value="([^"]*)"', option.group(0), re.I)
                if value and value.group(1):
                    coin = value.group(1)
            else:
                value = re.search(r'<option[^>]*value="([^"]+)"', select.group(0), re.I)
                if value:
                    coin = value.group(1)
        return token_match.group(1), coin

    @staticmethod
    def _form_value(html: str, field: str) -> str | None:
        match = re.search(rf'name="cbid\.pools\.default\.{field}"[^>]*value="([^"]*)"', html)
        return match.group(1) if match else None

    def _load_form(self) -> tuple[str, str, str]:
        response = self.session.get(
            urljoin(self.base, POOL_PATH),
            timeout=self.timeout,
            allow_redirects=True,
        )
        if response.status_code != 200 or 'name="luci_password"' in response.text:
            raise WhatsminerError("Whatsminer web UI session expired before the pool form loaded.")
        token, coin = self._parse_pool_form(response.text)
        return token, coin, response.text

    # -- public API ------------------------------------------------------

    def apply_pools(
        self,
        pool_url: str,
        worker: str,
        pool_password: str = "x",
    ) -> dict[str, Any]:
        """Save all three pools through LuCI and restart mining."""

        self._login()
        token, coin, current_html = self._load_form()

        # A repeat apply with identical URL/worker should not restart mining.
        if all(
            self._form_value(current_html, f"pool{index}url") == pool_url
            and self._form_value(current_html, f"pool{index}user") == worker
            and self._form_value(current_html, f"pool{index}pw") == pool_password
            for index in ("1", "2", "3")
        ):
            return {
                "success": True,
                "message": "Pools already matched on all 3 slots; no restart needed",
                "verification": "accepted",
                "api": "web",
            }

        payload: dict[str, str] = {
            "token": token,
            "cbi.submit": "1",
            "cbid.pools.default.coin_type": coin,
        }
        for index in ("1", "2", "3"):
            payload[f"cbid.pools.default.pool{index}url"] = pool_url
            payload[f"cbid.pools.default.pool{index}user"] = worker
            payload[f"cbid.pools.default.pool{index}pw"] = pool_password
        payload["cbi.apply"] = "Save & Apply"

        response = self.session.post(
            urljoin(self.base, POOL_PATH),
            data=payload,
            timeout=self.timeout,
            allow_redirects=True,
        )
        if response.status_code != 200 or 'name="luci_password"' in response.text:
            raise WhatsminerError("Whatsminer web UI rejected the pool form (login failed).")

        # Read the form back before restarting: some firmware accepts the POST
        # but silently discards a field.
        check = self.session.get(
            urljoin(self.base, POOL_PATH),
            timeout=self.timeout,
            allow_redirects=True,
        )
        if check.status_code != 200:
            raise WhatsminerError("Could not verify the saved Whatsminer web-UI pool form.")
        for index in ("1", "2", "3"):
            saved = re.search(
                rf'name="cbid\.pools\.default\.pool{index}user"[^>]*value="([^"]*)"',
                check.text,
            )
            if saved and saved.group(1) != worker:
                raise WhatsminerError(
                    "Whatsminer web UI did not save the worker name. "
                    "Try enabling API write access in WhatsminerTool."
                )

        restart = self.session.get(
            urljoin(self.base, RESTART_PATH),
            timeout=self.timeout,
            allow_redirects=True,
        )
        if restart.status_code != 200:
            raise WhatsminerError(
                "Whatsminer saved the pools but the restart action failed. "
                "Power-cycle the miner or restart it from its web UI."
            )
        return {
            "success": True,
            "message": "Pools applied through the miner web UI; mining restarted",
            "verification": "accepted",
            "api": "web",
        }
