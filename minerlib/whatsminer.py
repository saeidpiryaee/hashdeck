"""MicroBT Whatsminer clients for API v2 (4028) and v3 (4433)."""

from __future__ import annotations

import base64
import hashlib
import json
import socket
import time
from typing import Any

from .crypto import aes_ecb_decrypt, aes_ecb_encrypt, md5_crypt


class WhatsminerError(RuntimeError):
    pass


PERMISSION_MESSAGE = (
    "The miner rejected the write. Whatsminer API write access is disabled "
    "or the password is not authorised. Use WhatsminerTool to enable API "
    "write access and set a non-default admin password."
)


def _decode_json_prefix(raw: bytes) -> Any:
    text = raw.decode("utf-8", errors="replace").lstrip("\x00 \t\r\n")
    decoder = json.JSONDecoder()
    try:
        value, _ = decoder.raw_decode(text)
        return value
    except ValueError as exc:
        raise WhatsminerError("Miner returned malformed JSON.") from exc


def _recv_exact(sock: socket.socket, length: int) -> bytes:
    data = bytearray()
    while len(data) < length:
        chunk = sock.recv(length - len(data))
        if not chunk:
            break
        data.extend(chunk)
    return bytes(data)


def _recv_json(sock: socket.socket, deadline: float, max_bytes: int = 4 * 1024 * 1024) -> Any:
    chunks = bytearray()
    while time.monotonic() < deadline and len(chunks) < max_bytes:
        try:
            chunk = sock.recv(65536)
        except socket.timeout:
            break
        if not chunk:
            break
        chunks.extend(chunk)
        try:
            return _decode_json_prefix(bytes(chunks))
        except WhatsminerError:
            continue
    if not chunks:
        raise WhatsminerError("No response from miner API.")
    return _decode_json_prefix(bytes(chunks))


def _v2_exchange(ip: str, payload: dict[str, Any], timeout: float = 4.0, port: int = 4028) -> Any:
    deadline = time.monotonic() + timeout
    try:
        with socket.create_connection((ip, port), timeout=timeout) as sock:
            sock.settimeout(max(0.2, min(timeout, deadline - time.monotonic())))
            sock.sendall(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
            try:
                sock.shutdown(socket.SHUT_WR)
            except OSError:
                pass
            return _recv_json(sock, deadline)
    except (OSError, WhatsminerError):
        raise
    except Exception as exc:  # pragma: no cover - defensive
        raise WhatsminerError(str(exc)) from exc


def _v3_exchange(ip: str, payload: dict[str, Any], timeout: float = 4.0, port: int = 4433) -> Any:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    try:
        with socket.create_connection((ip, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(len(raw).to_bytes(4, "little") + raw)
            header = _recv_exact(sock, 4)
            if len(header) < 4:
                raise WhatsminerError("Incomplete API v3 response.")
            length = int.from_bytes(header, "little")
            if length <= 0 or length > 4 * 1024 * 1024:
                raise WhatsminerError("Invalid API v3 frame length.")
            body = _recv_exact(sock, length)
            if len(body) != length:
                raise WhatsminerError("Incomplete API v3 frame.")
            return _decode_json_prefix(body)
    except (OSError, ValueError, WhatsminerError):
        raise
    except Exception as exc:  # pragma: no cover - defensive
        raise WhatsminerError(str(exc)) from exc


def _modern_msg(payload: Any) -> dict[str, Any] | None:
    if isinstance(payload, dict) and payload.get("Code") == 131 and isinstance(payload.get("Msg"), dict):
        return payload["Msg"]
    return None


def _summary_from(payload: Any) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    if isinstance(payload.get("SUMMARY"), list) and payload["SUMMARY"]:
        return payload["SUMMARY"][0]
    msg = _modern_msg(payload)
    if msg:
        if isinstance(msg.get("SUMMARY"), list) and msg["SUMMARY"]:
            return msg["SUMMARY"][0]
        if any(key in msg for key in ("MHS av", "MHS 1m", "GHS av", "HS RT", "Power Mode")):
            return msg
    return None


def _pools_from(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    raw = payload.get("POOLS")
    if raw is None:
        msg = _modern_msg(payload)
        if msg:
            raw = msg.get("POOLS")
            if raw is None and isinstance(msg, list):
                raw = msg
        elif payload.get("Code") == 131 and isinstance(payload.get("Msg"), list):
            # API v2 firmware wraps the pool array directly in Msg.
            raw = payload["Msg"]
    if not isinstance(raw, list):
        return []
    pools = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        url = str(item.get("URL") or item.get("url") or "").strip()
        user = str(item.get("User") or item.get("user") or "").strip()
        if not url and not user:
            continue
        pools.append(
            {
                "index": int(item.get("POOL", item.get("index", index)) or 0),
                "url": url,
                "user": user,
                "status": str(item.get("Status") or item.get("status") or "configured"),
                "active": bool(item.get("Stratum Active") or item.get("stratum-active") or item.get("active")),
            }
        )
    return pools


def _pool_values_match(
    pools: list[dict[str, Any]],
    pool_url: str,
    worker: str,
    slots: int = 3,
) -> bool:
    """Return True when the first ``slots`` pools show the requested values."""

    if len(pools) < slots:
        return False
    for pool in pools[:slots]:
        if str(pool.get("url") or "").strip() != pool_url:
            return False
        if str(pool.get("user") or "").strip() != worker:
            return False
    return True


def _info_from(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    if isinstance(payload.get("Msg"), dict):
        return payload["Msg"]
    for key in ("INFO", "info"):
        if isinstance(payload.get(key), dict):
            return payload[key]
    return payload


def _version_from(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    msg = payload.get("Msg")
    if isinstance(msg, dict):
        return msg
    if isinstance(payload.get("VERSION"), list) and payload["VERSION"]:
        return payload["VERSION"][0]
    return {}


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class WhatsminerV2:
    default_port = 4028

    def __init__(
        self,
        ip: str,
        password: str = "admin",
        timeout: float = 4.0,
        port: int = 4028,
    ):
        self.ip = ip
        self.password = password or "admin"
        self.timeout = timeout
        self.port = port or self.default_port
        self._token: dict[str, str] | None = None

    def read(self, command: str, **params: Any) -> Any:
        return _v2_exchange(self.ip, {"cmd": command, **params}, self.timeout, self.port)

    def _authenticate(self) -> dict[str, str]:
        response = self.read("get_token")
        msg = _modern_msg(response)
        if msg is None and isinstance(response, dict) and isinstance(response.get("Msg"), dict):
            msg = response["Msg"]
        if not isinstance(msg, dict) or not msg.get("salt") or not msg.get("newsalt"):
            raise WhatsminerError("Could not obtain a Whatsminer API token.")

        salted = md5_crypt(self.password, "$1$" + str(msg["salt"]) + "$")
        key = salted.rsplit("$", 1)[-1]
        signed = md5_crypt(key + str(msg.get("time", "")), "$1$" + str(msg["newsalt"]) + "$")
        sign = signed.rsplit("$", 1)[-1]
        token = {
            "sign": sign,
            "key": key,
            "token": f"{msg.get('time', '')},{msg['newsalt']},{sign}",
        }
        self._token = token
        return token

    def _write_once(self, command: str, params: dict[str, Any]) -> Any:
        if self._token is None:
            self._authenticate()
        token = self._token or {}
        body = json.dumps({"token": token.get("sign"), "cmd": command, **params}, separators=(",", ":"))
        key = hashlib.sha256(token.get("key", "").encode("utf-8")).digest()
        encrypted = base64.b64encode(aes_ecb_encrypt(body.encode("utf-8"), key)).decode("ascii")
        response = _v2_exchange(self.ip, {"enc": 1, "data": encrypted}, self.timeout, self.port)
        # Older firmware answers {"enc": 1, "data": "<ciphertext>"}; newer
        # firmware (for example the H616) puts the ciphertext directly in
        # "enc".  Missing the second form hides permission errors and makes a
        # denied write look successful.
        if isinstance(response, dict) and response.get("enc"):
            payload = response.get("enc")
            if payload is True or payload == 1:
                payload = response.get("data")
            if isinstance(payload, str) and payload:
                decrypted = aes_ecb_decrypt(base64.b64decode(payload), key)
                text = decrypted.decode("utf-8", errors="replace").rstrip("\x00")
                try:
                    return json.loads(text)
                except ValueError as exc:
                    raise WhatsminerError(
                        "Could not decode the Whatsminer encrypted response."
                    ) from exc
        return response

    def write(self, command: str, **params: Any) -> Any:
        response = self._write_once(command, params)
        code = response.get("Code") if isinstance(response, dict) else None
        if code == 135:
            self._token = None
            response = self._write_once(command, params)
            code = response.get("Code") if isinstance(response, dict) else None
        if code == 45:
            raise WhatsminerError(PERMISSION_MESSAGE)
        if isinstance(response, dict) and "Code" in response and code != 131:
            message = response.get("Msg") or response.get("Description") or f"API code {code}"
            raise WhatsminerError(f"Whatsminer rejected the command: {message}")
        return response

    def probe(self) -> dict[str, Any] | None:
        try:
            summary_raw = self.read("summary")
        except Exception:
            return None
        summary = _summary_from(summary_raw)
        if summary is None:
            # Some API v2 firmware returns a bare object for summary.
            summary = _modern_msg(summary_raw)
        looks_like = isinstance(summary, dict) and any(
            key in summary
            for key in (
                "MHS av",
                "MHS 1m",
                "GHS av",
                "Power Mode",
                "Factory GHS",
                "HS RT",
                "Chip Temp Avg",
            )
        )
        if not looks_like:
            return None

        pools: list[dict[str, Any]] = []
        try:
            pools = _pools_from(self.read("pools"))
        except Exception:
            pass

        info: dict[str, Any] = {}
        try:
            info = _info_from(self.read("get_miner_info", info="miner_type,hostname,mac,minersn,ip,proto"))
        except Exception:
            pass

        version: dict[str, Any] = {}
        try:
            version = _version_from(self.read("get_version"))
        except Exception:
            pass

        model = str(
            info.get("miner_type")
            or info.get("minerType")
            or info.get("model")
            or version.get("platform")
            or "Whatsminer"
        ).strip()
        if model and not model.lower().startswith("whats"):
            model = f"Whatsminer {model}"

        mhs = _as_float(summary.get("MHS av") or summary.get("MHS 1m") or summary.get("GHS av"))
        unit = "GH" if summary.get("GHS av") is not None and summary.get("MHS av") is None else "MH"
        hashrate_ths = (mhs / 1_000_000) if unit == "MH" else (mhs / 1_000)
        temp = _as_float(summary.get("Chip Temp Avg") or summary.get("Temperature"))
        health = self.health()

        return {
            "vendor": "whatsminer",
            "model": model,
            "firmware": str(version.get("fw_ver") or version.get("firmware") or "").strip(),
            "hostname": str(info.get("hostname") or "").strip(),
            "mac": str(info.get("mac") or "").strip(),
            "pools": pools,
            "control": True,
            "control_error": "",
            "api": "v2",
            "apis": {"v2": True, "v3": False},
            "hashrate_ths": round(hashrate_ths, 2),
            "temp_c": round(temp, 1) if temp else None,
            "health": health,
            "warning": "If API write access is disabled, HashDeck uses the miner web UI as a fallback.",
        }

    def read_pools(self) -> list[dict[str, Any]]:
        try:
            return _pools_from(self.read("pools"))
        except Exception:
            return []

    def health(self) -> dict[str, Any]:
        """Read fans, temperatures, power and per-board hash rate."""

        from .health import finalize, make_board, make_fan

        summary = {}
        try:
            summary = _summary_from(self.read("summary")) or {}
        except Exception:
            pass
        boards: list[dict[str, Any]] = []
        try:
            payload = self.read("edevs")
            raw = payload.get("DEVS") if isinstance(payload, dict) else None
            if raw is None and isinstance(payload, dict):
                msg = _modern_msg(payload)
                if isinstance(msg, dict):
                    raw = msg.get("DEVS")
            for index, device in enumerate(raw or []):
                if not isinstance(device, dict):
                    continue
                boards.append(
                    make_board(
                        int(device.get("Slot", index) or index),
                        temp_c=device.get("Temperature"),
                        chip_temp_c=(
                            device.get("Chip Temp Max")
                            or device.get("Chip Temp Avg")
                            or device.get("Chip Temp")
                        ),
                        hashrate_ths=(_as_float(device.get("MHS av")) / 1_000_000.0)
                        if device.get("MHS av") is not None
                        else None,
                        chips=device.get("Effective Chips"),
                    )
                )
        except Exception:
            pass

        fans: list[dict[str, Any]] = []
        fan_in = _as_float(summary.get("Fan Speed In"))
        fan_out = _as_float(summary.get("Fan Speed Out"))
        for index, value in enumerate((fan_in, fan_out)):
            if value is not None and value > 0:
                fans.append(make_fan(index, rpm=value))

        mhs = _as_float(summary.get("MHS av") or summary.get("MHS 1m") or summary.get("HS RT"))
        hashrate_ths = (mhs / 1_000_000.0) if mhs is not None else None
        power_w = _as_float(summary.get("Power"))
        uptime_s = _as_float(summary.get("Elapsed") or summary.get("Uptime"))
        health = {
            "hashrate_ths": round(hashrate_ths, 2) if hashrate_ths else None,
            "power_w": round(power_w, 1) if power_w else None,
            "uptime_s": int(uptime_s) if uptime_s is not None else None,
            "boards": boards,
            "fans": fans,
            "source": "cgminer",
        }
        if hashrate_ths and power_w:
            health["efficiency_j_th"] = round(power_w / hashrate_ths, 1)
        return finalize(health)

    def _verify_pools(self, pool_url: str, worker: str, timeout: float = 12.0) -> None:
        deadline = time.monotonic() + timeout
        while True:
            try:
                pools = _pools_from(self.read("pools"))
            except Exception:
                pools = []
            if _pool_values_match(pools, pool_url, worker):
                return
            if time.monotonic() >= deadline:
                break
            time.sleep(0.5)
        raise WhatsminerError(
            "The miner accepted the write but still reports different pools. "
            "API write access is probably read-only; enable it in WhatsminerTool."
        )

    def apply_pools(
        self,
        pool_url: str,
        worker: str,
        pool_password: str = "x",
        verify_timeout: float = 12.0,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {}
        for slot in ("1", "2", "3"):
            params[f"pool{slot}"] = pool_url
            params[f"worker{slot}"] = worker
            params[f"passwd{slot}"] = pool_password

        self.write("update_pools", **params)
        self._verify_pools(pool_url, worker, timeout=verify_timeout)
        return {
            "success": True,
            "message": "Pool update confirmed on all 3 slots",
            "verification": "confirmed",
        }


class WhatsminerV3:
    default_port = 4433

    def __init__(
        self,
        ip: str,
        account: str = "admin",
        password: str = "admin",
        timeout: float = 4.0,
        port: int = 4433,
    ):
        self.ip = ip
        self.account = account or "admin"
        self.password = password or "admin"
        self.timeout = timeout
        self.port = port or self.default_port
        self._salt: str | None = None

    def read(self, command: str, param: Any = None) -> Any:
        payload: dict[str, Any] = {"cmd": command}
        if param is not None:
            payload["param"] = param
        return _v3_exchange(self.ip, payload, self.timeout, self.port)

    def _get_salt(self) -> str:
        if self._salt:
            return self._salt
        response = self.read("get.device.info", "salt")
        if not isinstance(response, dict) or response.get("code") != 0:
            raise WhatsminerError("Could not obtain a Whatsminer API v3 salt.")
        msg = response.get("msg") or {}
        salt = msg.get("salt") if isinstance(msg, dict) else None
        if not salt:
            raise WhatsminerError("Whatsminer API v3 did not return a salt.")
        self._salt = str(salt)
        return self._salt

    def _auth(self, command: str) -> tuple[int, str, bytes]:
        timestamp = int(time.time())
        digest = hashlib.sha256(
            f"{command}{self.password}{self._get_salt()}{timestamp}".encode("utf-8")
        ).digest()
        token = base64.b64encode(digest).decode("ascii")[:8]
        return timestamp, token, digest

    def _write(self, command: str, param: Any, account: str | None = None) -> Any:
        timestamp, token, key = self._auth(command)
        encrypted_param = None
        if param is not None:
            raw = json.dumps(param, separators=(",", ":")).encode("utf-8")
            encrypted_param = base64.b64encode(aes_ecb_encrypt(raw, key)).decode("ascii")
        payload = {
            "cmd": command,
            "ts": timestamp,
            "token": token,
            "account": account or self.account,
        }
        if encrypted_param is not None:
            payload["param"] = encrypted_param
        response = _v3_exchange(self.ip, payload, self.timeout, self.port)
        code = response.get("code") if isinstance(response, dict) else None
        if code == -4:
            self._salt = None
            raise WhatsminerError(PERMISSION_MESSAGE)
        if code != 0:
            message = response.get("msg") if isinstance(response, dict) else "unknown error"
            raise WhatsminerError(f"Whatsminer rejected the command: {message}")
        return response

    def probe(self) -> dict[str, Any] | None:
        try:
            salt_response = self.read("get.device.info", "salt")
        except Exception:
            return None
        if not isinstance(salt_response, dict) or salt_response.get("code") != 0:
            return None
        msg = salt_response.get("msg") or {}
        if isinstance(msg, dict) and msg.get("salt"):
            self._salt = str(msg["salt"])
        else:
            return None

        device: dict[str, Any] = {}
        try:
            response = self.read("get.device.info")
            if isinstance(response, dict) and response.get("code") == 0:
                device = response.get("msg") or {}
        except Exception:
            pass

        miner_info = device.get("miner") if isinstance(device, dict) else {}
        network = device.get("network") if isinstance(device, dict) else {}
        system = device.get("system") if isinstance(device, dict) else {}
        if not isinstance(miner_info, dict):
            miner_info = {}
        if not isinstance(network, dict):
            network = {}
        if not isinstance(system, dict):
            system = {}

        model = str(miner_info.get("type") or miner_info.get("model") or "").strip()
        if model and not model.lower().startswith("whats"):
            model = f"Whatsminer {model}"
        if not model:
            model = "Whatsminer"

        pools: list[dict[str, Any]] = []
        hashrate_ths = 0.0
        temp_c = None
        try:
            response = self.read("get.miner.status", "pools")
            if isinstance(response, dict) and response.get("code") == 0:
                status = response.get("msg") or {}
                if isinstance(status, dict):
                    for index, pool in enumerate(status.get("pools") or []):
                        if not isinstance(pool, dict):
                            continue
                        url = str(pool.get("url") or "").strip()
                        user = str(
                            pool.get("worker_name")
                            or pool.get("worker")
                            or pool.get("user")
                            or pool.get("account")
                            or ""
                        ).strip()
                        if not url and not user:
                            continue
                        pools.append(
                            {
                                "index": index,
                                "url": url,
                                "user": user,
                                "status": str(pool.get("status") or "configured"),
                                "active": bool(pool.get("stratum-active")),
                            }
                        )
        except Exception:
            pass

        try:
            response = self.read("get.miner.status", "summary")
            if isinstance(response, dict) and response.get("code") == 0:
                summary = (response.get("msg") or {}).get("summary") or {}
                if isinstance(summary, dict):
                    hashrate_ths = _as_float(
                        summary.get("hash-average")
                        or summary.get("hash-realtime")
                        or summary.get("hash-1min")
                    )
                    value = summary.get("chip-temp-avg")
                    if value is not None:
                        temp_c = round(_as_float(value), 1)
        except Exception:
            pass

        return {
            "vendor": "whatsminer",
            "model": model,
            "firmware": str(system.get("fwversion") or system.get("firmware") or "").strip(),
            "hostname": str(network.get("hostname") or "").strip(),
            "mac": str(network.get("mac") or "").strip(),
            "pools": pools,
            "control": True,
            "control_error": "",
            "api": "v3",
            "apis": {"v2": False, "v3": True},
            "hashrate_ths": round(hashrate_ths, 2),
            "temp_c": temp_c,
            "health": self.health(),
            "warning": "If API write access is disabled, HashDeck uses the miner web UI as a fallback.",
        }

    def health(self) -> dict[str, Any]:
        """Read summary and per-board telemetry through API v3."""

        from .health import finalize, make_board, make_fan

        summary: dict[str, Any] = {}
        devices: list[dict[str, Any]] = []
        try:
            response = self.read("get.miner.status", "summary+edevs")
            if isinstance(response, dict) and response.get("code") == 0:
                message = response.get("msg") or {}
                if isinstance(message, dict):
                    summary = message.get("summary") or {}
                    devices = message.get("edevs") or []
        except Exception:
            pass

        boards: list[dict[str, Any]] = []
        board_temperatures = summary.get("board-temperature")
        if not isinstance(board_temperatures, list):
            board_temperatures = []
        for index, device in enumerate(devices):
            if not isinstance(device, dict):
                continue
            slot = int(device.get("slot", device.get("id", index)) or index)
            board_temp = None
            if 0 <= slot < len(board_temperatures):
                board_temp = board_temperatures[slot]
            boards.append(
                make_board(
                    slot,
                    temp_c=board_temp,
                    chip_temp_c=device.get("chip-temp-max") or device.get("chip-temp-avg"),
                    hashrate_ths=device.get("hash-average"),
                    chips=device.get("effective-chips"),
                )
            )

        fans: list[dict[str, Any]] = []
        for index, key in enumerate(("fan-speed-in", "fan-speed-out")):
            value = _as_float(summary.get(key))
            if value is not None and value > 0:
                fans.append(make_fan(index, rpm=value))

        hashrate_ths = _as_float(summary.get("hash-average") or summary.get("hash-1min"))
        power_w = _as_float(summary.get("power-realtime") or summary.get("power-5min"))
        uptime_s = _as_float(summary.get("elapsed") or summary.get("bootup-time"))
        health = {
            "hashrate_ths": round(hashrate_ths, 2) if hashrate_ths else None,
            "power_w": round(power_w, 1) if power_w else None,
            "uptime_s": int(uptime_s) if uptime_s is not None else None,
            "boards": boards,
            "fans": fans,
            "source": "v3",
        }
        if hashrate_ths and power_w:
            health["efficiency_j_th"] = round(power_w / hashrate_ths, 1)
        return finalize(health)

    def _status_pools(self) -> list[dict[str, Any]]:
        response = self.read("get.miner.status", "pools")
        if not isinstance(response, dict) or response.get("code") != 0:
            return []
        message = response.get("msg") or {}
        raw = message.get("pools") if isinstance(message, dict) else None
        if not isinstance(raw, list):
            return []
        pools: list[dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            pools.append(
                {
                    "url": str(item.get("url") or "").strip(),
                    "user": str(
                        item.get("account")
                        or item.get("worker_name")
                        or item.get("worker")
                        or item.get("user")
                        or ""
                    ).strip(),
                }
            )
        return pools

    def read_pools(self) -> list[dict[str, Any]]:
        try:
            return self._status_pools()
        except Exception:
            return []

    def _verify_pools(self, pool_url: str, worker: str, timeout: float = 12.0) -> None:
        deadline = time.monotonic() + timeout
        while True:
            try:
                pools = self._status_pools()
            except Exception:
                pools = []
            if _pool_values_match(pools, pool_url, worker):
                return
            if time.monotonic() >= deadline:
                break
            time.sleep(0.5)
        raise WhatsminerError(
            "The miner accepted the write but still reports different pools. "
            "API write access is probably read-only; enable it in WhatsminerTool."
        )

    def apply_pools(
        self,
        pool_url: str,
        worker: str,
        pool_password: str = "x",
        verify_timeout: float = 12.0,
    ) -> dict[str, Any]:
        pools = [
            {"pool": pool_url, "worker": worker, "passwd": pool_password}
            for _ in range(3)
        ]

        attempts: list[tuple[str, str]] = [(self.account, self.password)]
        for candidate in (("super", self.password), ("super", "super")):
            if candidate not in attempts:
                attempts.append(candidate)

        permission_error: WhatsminerError | None = None
        for account, password in attempts:
            previous_account, previous_password = self.account, self.password
            self.account, self.password = account, password
            try:
                self._write("set.miner.pools", pools, account=account)
                self._verify_pools(pool_url, worker, timeout=verify_timeout)
                return {
                    "success": True,
                    "message": "Pool update confirmed on all 3 slots",
                    "verification": "confirmed",
                }
            except WhatsminerError as exc:
                if "rejected the write" not in str(exc):
                    raise
                permission_error = exc
                # A permission failure is returned before any write happens,
                # so trying a different default account is safe.
                self._salt = None
            finally:
                self.account, self.password = previous_account, previous_password

        raise permission_error or WhatsminerError(PERMISSION_MESSAGE)


def detect(ip: str, timeout: float = 4.0) -> dict[str, Any] | None:
    """Try both Whatsminer API generations and merge the result."""

    records = []
    try:
        v2 = WhatsminerV2(ip, timeout=timeout).probe()
        if v2:
            records.append(v2)
    except Exception:
        pass
    try:
        v3 = WhatsminerV3(ip, timeout=timeout).probe()
        if v3:
            records.append(v3)
    except Exception:
        pass
    if not records:
        return None

    preferred = next((record for record in records if record.get("api") == "v3"), records[0])
    preferred["apis"] = {
        "v2": any(record.get("api") == "v2" for record in records),
        "v3": any(record.get("api") == "v3" for record in records),
    }
    # Prefer the most informative model/name fields across both APIs.
    for record in records:
        if record.get("model") and record["model"] != "Whatsminer":
            preferred["model"] = record["model"]
            break
    if not preferred.get("pools"):
        for record in records:
            if record.get("pools"):
                preferred["pools"] = record["pools"]
                break
    if not preferred.get("hashrate_ths"):
        preferred["hashrate_ths"] = max((record.get("hashrate_ths") or 0 for record in records), default=0)
    return preferred
