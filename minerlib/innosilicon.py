"""Innosilicon client (web REST API with a cgminer read fallback).

Innosilicon firmware exposes ``/api/auth`` plus JSON commands such as ``getAll``
and ``updatePools`` on port 80. Older units expose only the cgminer API on
4028. Reads prefer the web API because it includes per-board telemetry; writes
use ``updatePools`` and are verified by reading the pools back.
"""

from __future__ import annotations

import time
from typing import Any

import requests

from . import cgminer
from .health import finalize, make_board, make_fan

try:  # self-signed certificates are common on miner web interfaces
    from urllib3.exceptions import InsecureRequestWarning

    requests.packages.urllib3.disable_warnings(InsecureRequestWarning)
except Exception:  # pragma: no cover
    pass


class InnosiliconError(RuntimeError):
    pass


def _float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _first_dict(*values: Any) -> dict[str, Any]:
    for value in values:
        if isinstance(value, dict):
            return value
        if isinstance(value, list) and value and isinstance(value[0], dict):
            return value[0]
    return {}


def _pools_from(payload: Any) -> list[dict[str, Any]]:
    raw: Any = payload
    if isinstance(payload, dict):
        raw = payload.get("pools") or payload.get("POOLS") or payload.get("data") or []
        if not raw:
            # Some firmware returns {"1": {...}, "2": {...}} with no wrapper.
            raw = [
                item
                for item in payload.values()
                if isinstance(item, dict)
                and any(
                    key in item
                    for key in ("url", "URL", "Pool", "pool", "user", "User", "UserName")
                )
            ]
    if isinstance(raw, dict):
        # Some firmware returns {"1": {...}, "2": {...}}.
        raw = [item for item in raw.values() if isinstance(item, dict)]
    if not isinstance(raw, list):
        return []
    pools: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        url = str(
            item.get("url")
            or item.get("URL")
            or item.get("Pool")
            or item.get("pool")
            or ""
        ).strip()
        user = str(
            item.get("user")
            or item.get("User")
            or item.get("UserName")
            or item.get("worker")
            or ""
        ).strip()
        if not url and not user:
            continue
        pools.append(
            {
                "index": index,
                "url": url,
                "user": user,
                "status": str(item.get("status") or item.get("Status") or "configured"),
                "active": bool(item.get("active") or item.get("Active")),
            }
        )
    return pools


class InnosiliconClient:
    def __init__(
        self,
        ip: str,
        username: str = "admin",
        password: str = "admin",
        timeout: float = 5.0,
        port: int = 80,
        rpc_port: int = 4028,
    ):
        self.ip = ip
        self.username = username or "admin"
        self.password = password or "admin"
        self.timeout = timeout
        self.port = port
        self.rpc_port = rpc_port
        self.session = requests.Session()
        self.session.verify = False
        self._token: str | None = None
        self._all: dict[str, Any] | None = None

    # ------------------------------------------------------------------ auth

    @property
    def base_url(self) -> str:
        return f"http://{self.ip}:{self.port}"

    def login(self) -> str:
        if self._token:
            return self._token
        response = None
        try:
            response = self.session.post(
                f"{self.base_url}/api/auth",
                data={"username": self.username, "password": self.password},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise InnosiliconError(f"Could not reach the Innosilicon web API: {exc}") from exc
        if response.status_code != 200:
            # A few firmware builds accept JSON instead of a form.
            try:
                response = self.session.post(
                    f"{self.base_url}/api/auth",
                    json={"username": self.username, "password": self.password},
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                raise InnosiliconError(
                    f"Could not reach the Innosilicon web API: {exc}"
                ) from exc
        if response.status_code != 200:
            raise InnosiliconError(
                f"Innosilicon login failed (HTTP {response.status_code}). Check the admin password."
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise InnosiliconError("Innosilicon returned an unexpected login response.") from exc
        token = str(payload.get("jwt") or payload.get("token") or payload.get("JWT") or "")
        if not token:
            raise InnosiliconError("Innosilicon login did not return a token.")
        self._token = token
        return token

    def _post(self, command: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        token = self.login()
        try:
            response = self.session.post(
                f"{self.base_url}/api/{command}",
                headers={"Authorization": f"Bearer {token}"},
                json=payload or {},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise InnosiliconError(f"Innosilicon API request failed: {exc}") from exc
        try:
            data = response.json()
        except ValueError as exc:
            raise InnosiliconError(
                f"Innosilicon returned a non-JSON reply to {command}."
            ) from exc
        if not isinstance(data, dict):
            raise InnosiliconError(f"Innosilicon returned an unexpected reply to {command}.")
        if not data.get("success", True) and str(data.get("token") or "") == "expired":
            self._token = None
            token = self.login()
            response = self.session.post(
                f"{self.base_url}/api/{command}",
                headers={"Authorization": f"Bearer {token}"},
                json=payload or {},
                timeout=self.timeout,
            )
            data = response.json()
        if data.get("success") is False:
            message = data.get("msg") or data.get("message") or "command failed"
            raise InnosiliconError(f"Innosilicon rejected {command}: {message}")
        return data

    # ------------------------------------------------------------------ reads

    def get_all(self) -> dict[str, Any]:
        if self._all is not None:
            return self._all
        payload = self._post("getAll")
        data = payload.get("all") if isinstance(payload.get("all"), dict) else payload
        if not isinstance(data, dict):
            raise InnosiliconError("Innosilicon getAll returned no telemetry.")
        self._all = data
        return data

    def overview(self) -> dict[str, Any]:
        try:
            payload = self._post("overview")
        except InnosiliconError:
            return {}
        return payload

    def read_pools(self) -> list[dict[str, Any]]:
        try:
            payload = self._post("pools")
            pools = _pools_from(payload)
            if pools:
                return pools
        except InnosiliconError:
            pass
        try:
            payload = cgminer.query(self.ip, "pools", timeout=self.timeout, port=self.rpc_port)
        except Exception:
            return []
        if isinstance(payload, dict):
            raw = payload.get("POOLS") or payload.get("POOL")
        elif isinstance(payload, list):
            raw = payload
        else:
            raw = []
        return _pools_from(raw)

    def looks_like_innosilicon(self) -> bool:
        try:
            data = self.get_all()
        except InnosiliconError:
            return False
        keys = {
            "total_hash",
            "chain",
            "fansSpeed",
            "running_mode",
            "mac",
            "power",
            "version",
        }
        return bool(keys & set(data.keys()))

    # ----------------------------------------------------------------- health

    def health(self) -> dict[str, Any]:
        data = self.get_all()
        boards: list[dict[str, Any]] = []
        for index, chain in enumerate(data.get("chain") or []):
            if not isinstance(chain, dict):
                continue
            rate = _float(chain.get("Hash Rate H"))
            if rate is None:
                rate_mh = _float(chain.get("Hash Rate"))
                rate = (rate_mh / 1000.0) if rate_mh is not None else None
            board = make_board(
                int(chain.get("ASC", index) or index),
                temp_c=chain.get("Temp min"),
                chip_temp_c=chain.get("Temp max"),
                hashrate_ths=rate,
                chips=chain.get("Effective Chips") or chain.get("Chip Count"),
                status=str(chain.get("Status") or ""),
            )
            boards.append(board)

        total = _first_dict(data.get("total_hash"))
        rate_h = _float(total.get("Hash Rate H"))
        rate_mh = _float(total.get("Hash Rate"))
        if rate_h is not None:
            hashrate_ths = rate_h
        elif rate_mh is not None:
            hashrate_ths = rate_mh / 1000.0
        else:
            hashrate_ths = sum(_float(b.get("hashrate_ths")) or 0 for b in boards) or None

        fans: list[dict[str, Any]] = []
        fan_ratio = _float(data.get("fansSpeed"))
        if fan_ratio is not None:
            # Innosilicon reports a percentage; approximate the RPM the same way
            # the vendor UI does (6000 RPM at 100%).
            fans.append(make_fan(0, rpm=fan_ratio * 60, percent=fan_ratio))

        uptime_s: float | None = None
        power_w = _float(data.get("power"))
        running = _first_dict(data.get("running_mode"))
        if not power_w:
            power_w = _float(running.get("power"))
        if uptime_s is None:
            try:
                stats = cgminer.query(self.ip, "stats", timeout=self.timeout, port=self.rpc_port)
                if isinstance(stats, dict):
                    for entry in stats.get("STATS") or []:
                        if isinstance(entry, dict) and entry.get("Elapsed") is not None:
                            uptime_s = _float(entry.get("Elapsed"))
                            if power_w is None:
                                power_w = _float(entry.get("power") or entry.get("Power"))
                            break
            except Exception:
                pass

        health = {
            "hashrate_ths": round(hashrate_ths, 2) if hashrate_ths else None,
            "power_w": round(power_w, 1) if power_w else None,
            "uptime_s": int(uptime_s) if uptime_s is not None else None,
            "boards": boards,
            "fans": fans,
            "source": "getAll",
        }
        if hashrate_ths and power_w:
            health["efficiency_j_th"] = round(power_w / hashrate_ths, 1)
        return finalize(health)

    # ------------------------------------------------------------------ probe

    def probe(self) -> dict[str, Any] | None:
        try:
            data = self.get_all()
        except InnosiliconError:
            return self._probe_read_only()

        pools = self.read_pools()
        health = self.health()
        overview = self.overview()
        version = _first_dict(overview.get("version"), data.get("version"))
        model = str(
            data.get("model")
            or data.get("type")
            or data.get("miner_type")
            or overview.get("type")
            or version.get("type")
            or "Innosilicon"
        ).strip()
        if model and "inno" not in model.lower():
            model = f"Innosilicon {model}"
        return {
            "vendor": "innosilicon",
            "model": model or "Innosilicon",
            "firmware": str(
                data.get("firmware")
                or data.get("fw_version")
                or version.get("fwver")
                or version.get("version")
                or ""
            ).strip(),
            "hostname": str(data.get("hostname") or "").strip(),
            "mac": str(data.get("mac") or version.get("ethaddr") or "").strip(),
            "pools": pools,
            "control": True,
            "control_error": "",
            "api": "web",
            "hashrate_ths": health.get("hashrate_ths"),
            "temp_c": health.get("max_temp_c"),
            "health": health,
            "warning": "Innosilicon support uses the web REST API and is verified after each write.",
        }

    def _probe_read_only(self) -> dict[str, Any] | None:
        try:
            response = self.session.get(f"{self.base_url}/", timeout=self.timeout)
            text = (response.text or "").lower()
        except requests.RequestException:
            text = ""
        if "innosilicon" not in text and "inno" not in text:
            return None
        return {
            "vendor": "innosilicon",
            "model": "Innosilicon",
            "firmware": "",
            "hostname": "",
            "mac": "",
            "pools": [],
            "control": False,
            "control_error": (
                "Innosilicon web UI found, but login failed. "
                "Check the admin username and password."
            ),
            "api": "web",
        }

    # ------------------------------------------------------------------ write

    def _verify_pools(self, pool_url: str, worker: str, timeout: float = 12.0) -> bool:
        deadline = time.monotonic() + timeout
        while True:
            pools = self.read_pools()
            if len(pools) >= 3 and all(
                str(pool.get("url") or "").strip() == pool_url
                and str(pool.get("user") or "").strip() == worker
                for pool in pools[:3]
            ):
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.6)

    def apply_pools(
        self,
        pool_url: str,
        worker: str,
        pool_password: str = "x",
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        for slot in (1, 2, 3):
            payload[f"Pool{slot}"] = pool_url
            payload[f"UserName{slot}"] = worker
            payload[f"Password{slot}"] = pool_password

        self._post("updatePools", payload)
        verified = self._verify_pools(pool_url, worker)
        if not verified:
            # Some firmware applies pool changes only after restarting cgminer.
            try:
                self._post("restartCgMiner")
            except InnosiliconError:
                pass
            verified = self._verify_pools(pool_url, worker, timeout=20.0)
        if not verified:
            raise InnosiliconError(
                "Innosilicon accepted the request but the live pools still differ. "
                "Check the miner web UI and try again."
            )
        return {
            "success": True,
            "message": (
                "Pool update confirmed on all 3 slots"
                + ("" if verified else "; the miner is restarting cgminer")
            ),
            "verification": "confirmed",
            "api": "web",
        }
