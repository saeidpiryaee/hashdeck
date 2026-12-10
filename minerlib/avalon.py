"""Canaan AvalonMiner client.

Avalon miners expose the classic CGMiner API on TCP port 4028 and, on newer
firmware, an authenticated HTTPS REST API on port 8443. Reads use port 4028
because it needs no login. Pool writes use the HTTPS API when available and
fall back to the legacy ``setpool`` command. Avalon saves pool changes and
applies them after a reboot, so the client verifies the saved configuration
first and then asks the miner to reboot.
"""

from __future__ import annotations

import re
from typing import Any

import requests

from . import cgminer
from .health import finalize, make_board, make_fan

try:  # keep scan output quiet when a device uses a self-signed certificate
    from urllib3.exceptions import InsecureRequestWarning

    requests.packages.urllib3.disable_warnings(InsecureRequestWarning)
except Exception:  # pragma: no cover
    pass


class AvalonError(RuntimeError):
    pass


_TEMP_SPLIT_RE = re.compile(r"[-,\s]+")


def _float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _as_map(payload: Any) -> dict[str, Any]:
    """Normalise a parsed CGMiner reply into a ``TYPE -> value`` mapping."""

    if isinstance(payload, dict):
        return payload
    if not isinstance(payload, list):
        return {}
    result: dict[str, Any] = {}
    for section in payload:
        if not isinstance(section, dict):
            continue
        name = str(section.get("_type") or "").upper()
        values = {key: value for key, value in section.items() if key != "_type"}
        if not name:
            continue
        if name in {"POOL", "STATS", "DEVS"}:
            key = name + "S"
            result.setdefault(key, []).append(values)
        elif name in result:
            existing = result[name]
            result[name] = (existing if isinstance(existing, list) else [existing]) + [values]
        else:
            result[name] = values
    return result


def _first(value: Any) -> dict[str, Any]:
    if isinstance(value, list) and value and isinstance(value[0], dict):
        return value[0]
    if isinstance(value, dict):
        return value
    return {}


def _pools_from(payload: dict[str, Any]) -> list[dict[str, Any]]:
    raw = payload.get("POOLS") or payload.get("POOL")
    if isinstance(raw, dict):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    pools: list[dict[str, Any]] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        url = str(item.get("URL") or item.get("Url") or "").strip()
        user = str(item.get("User") or item.get("Worker") or "").strip()
        if not url and not user:
            continue
        pools.append(
            {
                "index": int(item.get("POOL", index) or index),
                "url": url,
                "user": user,
                "status": str(item.get("Status") or "configured"),
                "active": str(item.get("Stratum Active") or "").lower() == "true",
            }
        )
    return pools


def _chip_temperatures(raw: Any) -> list[float]:
    if raw is None:
        return []
    values: list[float] = []
    for part in _TEMP_SPLIT_RE.split(str(raw)):
        number = _float(part)
        if number is not None and 0 < number < 150:
            values.append(number)
    return values


class AvalonClient:
    def __init__(
        self,
        ip: str,
        username: str = "admin",
        password: str = "admin",
        timeout: float = 4.0,
        port: int = 4028,
        rest_port: int = 8443,
    ):
        self.ip = ip
        self.username = username or "admin"
        self.password = password or "admin"
        self.timeout = timeout
        self.port = port
        self.rest_port = rest_port
        self._token: str | None = None

    # ------------------------------------------------------------------ reads

    def _read(self, command: str) -> dict[str, Any]:
        try:
            payload = cgminer.query(self.ip, command, timeout=self.timeout, port=self.port)
        except Exception as exc:  # noqa: BLE001 - callers treat this as no data
            raise AvalonError(str(exc)) from exc
        return _as_map(payload)

    def version(self) -> dict[str, Any]:
        return _first(self._read("version").get("VERSION"))

    def summary(self) -> dict[str, Any]:
        return _first(self._read("summary").get("SUMMARY"))

    def estats(self) -> list[dict[str, Any]]:
        raw = self._read("estats").get("STATS")
        if isinstance(raw, dict):
            return [raw]
        return [item for item in (raw or []) if isinstance(item, dict)]

    def read_pools(self) -> list[dict[str, Any]]:
        try:
            return _pools_from(self._read("pools"))
        except AvalonError:
            return []

    def looks_like_avalon(self) -> bool:
        try:
            version = self.version()
        except AvalonError:
            return False
        markers = " ".join(str(value) for value in version.values()).lower()
        if any(word in markers for word in ("avalon", "canaan")):
            return True
        if version.get("HWTYPE") or version.get("DNA"):
            return True
        return False

    # ----------------------------------------------------------------- health

    def health(self) -> dict[str, Any]:
        summary: dict[str, Any] = {}
        stats: list[dict[str, Any]] = []
        try:
            summary = self.summary()
        except AvalonError:
            pass
        try:
            stats = self.estats()
        except AvalonError:
            pass

        boards: list[dict[str, Any]] = []
        fans: list[dict[str, Any]] = []
        power_w: float | None = None
        uptime_s: float | None = None

        for index, entry in enumerate(stats):
            chip_values: list[float] = []
            for slot in range(8):
                chip_values.extend(_chip_temperatures(entry.get(f"PVT_T{slot}")))
            chip_temp = max(chip_values) if chip_values else _float(
                entry.get("TMax") or entry.get("Chip Temp Max")
            )
            board_temp = _float(entry.get("TAvg") or entry.get("Temp"))
            rate = _float(entry.get("GHSavg") or entry.get("GHS avg") or entry.get("GHSmm"))
            hashrate_ths = (rate / 1000.0) if rate is not None else None
            board = make_board(
                index,
                temp_c=board_temp,
                chip_temp_c=chip_temp,
                hashrate_ths=hashrate_ths,
                chips=len(chip_values) or entry.get("Chip Count"),
            )
            boards.append(board)

            if power_w is None:
                value = _float(entry.get("Power") or entry.get("Power(W)"))
                if value is not None and value > 0:
                    power_w = value
            if uptime_s is None:
                value = _float(entry.get("Elapsed"))
                if value is not None:
                    uptime_s = value
            for fan_index in range(1, 9):
                speed = _float(entry.get(f"Fan{fan_index}"))
                if speed is not None and speed > 0:
                    fans.append(
                        make_fan(
                            len(fans),
                            rpm=speed,
                            percent=_float(entry.get("FanR")),
                        )
                    )

        mhs = _float(
            summary.get("MHS av")
            or summary.get("MHS 1m")
            or summary.get("MHS 5s")
            or summary.get("MHS 30s")
        )
        hashrate_ths = (mhs / 1_000_000.0) if mhs is not None else None
        if not hashrate_ths:
            board_total = sum(_float(b.get("hashrate_ths")) or 0 for b in boards)
            hashrate_ths = board_total or None
        if uptime_s is None:
            uptime_s = _float(summary.get("Elapsed"))

        health = {
            "hashrate_ths": round(hashrate_ths, 2) if hashrate_ths else hashrate_ths,
            "power_w": round(power_w, 1) if power_w else None,
            "uptime_s": int(uptime_s) if uptime_s is not None else None,
            "boards": boards,
            "fans": fans,
            "source": "estats" if stats else "summary",
        }
        if hashrate_ths and power_w:
            health["efficiency_j_th"] = round(power_w / hashrate_ths, 1)
        return finalize(health)

    # ------------------------------------------------------------------ probe

    def probe(self) -> dict[str, Any] | None:
        if not self.looks_like_avalon():
            return None
        try:
            version = self.version()
        except AvalonError:
            version = {}
        pools = self.read_pools()
        health = self.health()
        model = str(version.get("PROD") or version.get("MODEL") or "AvalonMiner").strip()
        if model and "avalon" not in model.lower():
            model = f"AvalonMiner {model}"
        return {
            "vendor": "avalon",
            "model": model or "AvalonMiner",
            "firmware": str(
                version.get("LVERSION")
                or version.get("CGVERSION")
                or version.get("BVERSION")
                or ""
            ).strip(),
            "hostname": "",
            "mac": str(version.get("MAC") or "").strip(),
            "pools": pools,
            "control": True,
            "control_error": "",
            "api": "cgminer",
            "hashrate_ths": health.get("hashrate_ths"),
            "temp_c": health.get("max_temp_c"),
            "health": health,
            "warning": (
                "Avalon saves pool changes and applies them after a reboot. "
                "HashDeck verifies the saved pools, then restarts the miner."
            ),
        }

    # ------------------------------------------------------------------ write

    def _verify_saved(self, pool_url: str, worker: str, timeout: float = 8.0) -> bool:
        import time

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
            time.sleep(0.5)

    def _rest_login(self) -> str:
        if self._token:
            return self._token
        response = requests.post(
            f"https://{self.ip}:{self.rest_port}/api/v1/token",
            json={
                "command": "token",
                "user": self.username,
                "password": self.password,
            },
            timeout=self.timeout,
            verify=False,
        )
        if response.status_code != 200:
            raise AvalonError(f"Avalon login failed (HTTP {response.status_code}).")
        payload = response.json()
        tokens = payload.get("Token") or []
        if isinstance(tokens, list) and tokens:
            token = str(tokens[0].get("Token") or "")
        else:
            token = str(payload.get("token") or "")
        if not token:
            raise AvalonError("Avalon login did not return an API token.")
        self._token = token
        return token

    def _rest_setpool(self, slot: int, pool_url: str, worker: str, password: str) -> None:
        token = self._rest_login()
        response = requests.post(
            f"https://{self.ip}:{self.rest_port}/api/v1/pools",
            headers={"Token": token},
            json={
                "command": "setpool",
                "parameter": f"{slot},{pool_url},{worker},{password}",
            },
            timeout=self.timeout,
            verify=False,
        )
        if response.status_code != 200:
            raise AvalonError(f"Avalon rejected the pool update (HTTP {response.status_code}).")
        payload = response.json()
        status = str((payload.get("STATUS") or {}).get("STATUS") or "").upper()
        code = str((payload.get("STATUS") or {}).get("Code") or "")
        if status == "E" or code == "45" or code == "132":
            message = (payload.get("STATUS") or {}).get("Msg") or "unknown error"
            raise AvalonError(f"Avalon rejected the pool update: {message}")

    def _legacy_setpool(self, slot: int, pool_url: str, worker: str, password: str) -> None:
        command = (
            f"setpool|{self.username},{self.password},{slot},"
            f"{pool_url},{worker},{password}"
        )
        response = cgminer.exchange_text(
            self.ip, command, timeout=self.timeout, port=self.port
        )
        lowered = response.lower()
        if "access denied" in lowered or ",code=45" in lowered or "code=45" in lowered:
            raise AvalonError(
                "This Avalon firmware only accepts pool writes over HTTPS (port 8443)."
            )
        if ",code=133" not in lowered and "code=133" not in lowered and "pool success" not in lowered:
            raise AvalonError(f"Avalon did not confirm the pool update: {response[:160]}")

    def _reboot(self, rest: bool) -> None:
        if rest:
            try:
                token = self._rest_login()
                requests.post(
                    f"https://{self.ip}:{self.rest_port}/api/v1/system/reboot",
                    headers={"Token": token},
                    json={"command": "reboot", "parameter": "0"},
                    timeout=self.timeout,
                    verify=False,
                )
                return
            except Exception:
                pass
        try:
            cgminer.exchange_text(
                self.ip, "ascset|0,reboot,0", timeout=self.timeout, port=self.port
            )
        except Exception:
            pass

    def apply_pools(
        self,
        pool_url: str,
        worker: str,
        pool_password: str = "x",
    ) -> dict[str, Any]:
        errors: list[str] = []
        used_rest = False

        try:
            for slot in range(3):
                self._rest_setpool(slot, pool_url, worker, pool_password)
            used_rest = True
        except Exception as exc:  # noqa: BLE001 - fall back to port 4028
            errors.append(str(exc))

        if not used_rest:
            try:
                for slot in range(3):
                    self._legacy_setpool(slot, pool_url, worker, pool_password)
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc))
                raise AvalonError(
                    "Could not write pools to this Avalon miner. "
                    + " | ".join(error for error in errors if error)
                ) from exc

        verified = self._verify_saved(pool_url, worker)
        self._reboot(used_rest)
        if not verified:
            raise AvalonError(
                "Avalon accepted the request but the saved pools still differ. "
                "The firmware may not support three pool slots; check the miner web UI."
            )
        return {
            "success": True,
            "message": (
                "Pools saved on all 3 slots"
                + (" through the HTTPS API" if used_rest else " through the legacy API")
                + "; the miner is rebooting to apply them"
            ),
            "verification": "confirmed",
            "rebooting": True,
            "api": "rest" if used_rest else "cgminer",
        }
