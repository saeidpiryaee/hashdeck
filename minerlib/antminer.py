"""Antminer HTTP CGI client (stock Bitmain firmware)."""

from __future__ import annotations

import re
import time
from typing import Any

import requests
from requests.auth import HTTPBasicAuth, HTTPDigestAuth

from . import cgminer
from .health import finalize, make_board, make_fan

try:  # keep scan output quiet when a device uses an untrusted certificate
    from urllib3.exceptions import InsecureRequestWarning

    requests.packages.urllib3.disable_warnings(InsecureRequestWarning)
except Exception:  # pragma: no cover
    pass


class AntminerError(RuntimeError):
    pass


_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def _title(html: str) -> str:
    match = _TITLE_RE.search(html or "")
    if not match:
        return ""
    return re.sub(r"\s+", " ", match.group(1)).strip()


def _looks_like_antminer(text: str) -> bool:
    lowered = (text or "").lower()
    return "antminer" in lowered or "antminer" in lowered.replace(" ", "") or "bitmain" in lowered


def _json_or_text(response: requests.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return response.text


def _as_float(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None


class AntminerClient:
    def __init__(self, ip: str, username: str = "root", password: str = "toor", timeout: float = 5.0):
        self.ip = ip
        self.username = username or "root"
        self.password = password
        self.timeout = timeout
        self.port = 80
        self._working_password: str | None = None
        self._auth_type: str | None = None
        self.title = ""

    @property
    def base_url(self) -> str:
        return f"http://{self.ip}:{self.port}"

    def _candidate_passwords(self) -> list[str]:
        values = [self.password, "toor", "root", ""]
        seen = set()
        result = []
        for value in values:
            if value is None:
                continue
            if value not in seen:
                seen.add(value)
                result.append(value)
        return result

    def _session(self, password: str, auth_type: str) -> requests.Session:
        session = requests.Session()
        if auth_type == "basic":
            session.auth = HTTPBasicAuth(self.username, password)
        else:
            session.auth = HTTPDigestAuth(self.username, password)
        session.headers.update({"User-Agent": "HashDeck/1.0"})
        return session

    def _request(
        self,
        method: str,
        path: str,
        *,
        session: requests.Session | None = None,
        password: str | None = None,
        auth_type: str = "digest",
        **kwargs: Any,
    ) -> requests.Response:
        if session is None:
            session = self._session(self._working_password or password or self.password, auth_type)
        return session.request(
            method,
            f"{self.base_url}{path}",
            timeout=self.timeout,
            **kwargs,
        )

    def get_public_title(self) -> str:
        """Read the web UI title without credentials, for vendor detection."""

        try:
            response = requests.get(
                f"{self.base_url}/",
                timeout=min(self.timeout, 2.5),
                headers={"User-Agent": "HashDeck/1.0"},
            )
            self.title = _title(response.text)
            return self.title
        except requests.RequestException:
            return ""

    def _try_credentials(self) -> tuple[requests.Session, str, str] | None:
        for auth_type in ("digest", "basic"):
            for password in self._candidate_passwords():
                session = self._session(password, auth_type)
                try:
                    response = session.get(
                        f"{self.base_url}/cgi-bin/miner_type.cgi",
                        timeout=self.timeout,
                    )
                except requests.RequestException:
                    return None
                if response.status_code == 200:
                    try:
                        data = response.json()
                    except ValueError:
                        data = None
                    if isinstance(data, dict) and (
                        data.get("miner_type") or data.get("minerType") or data.get("subtype")
                    ):
                        return session, password, auth_type
                    # Some older stock firmware serves HTML from miner_type.cgi
                    # but still exposes the configuration CGI.
                    try:
                        conf_resp = session.get(
                            f"{self.base_url}/cgi-bin/get_miner_conf.cgi",
                            timeout=self.timeout,
                        )
                    except requests.RequestException:
                        continue
                    if conf_resp.status_code == 200 and isinstance(_json_or_text(conf_resp), dict):
                        return session, password, auth_type
                # Firmware that does not expose miner_type.cgi at all.
                elif response.status_code in (404, 403):
                    try:
                        conf_resp = session.get(
                            f"{self.base_url}/cgi-bin/get_miner_conf.cgi",
                            timeout=self.timeout,
                        )
                    except requests.RequestException:
                        continue
                    if conf_resp.status_code == 200 and isinstance(_json_or_text(conf_resp), dict):
                        return session, password, auth_type
        return None

    def probe(self) -> dict[str, Any] | None:
        """Return a miner record when this host looks like an Antminer."""

        title = self.get_public_title()
        found = self._try_credentials()
        if found is None:
            if _looks_like_antminer(title):
                return {
                    "vendor": "antminer",
                    "model": self._model_from_title(title) or "Antminer",
                    "firmware": "",
                    "hostname": "",
                    "mac": "",
                    "pools": [],
                    "control": False,
                    "control_error": "Web UI found, but login failed. Check the root password.",
                    "api": "http",
                    "title": title,
                }
            return None

        session, password, auth_type = found
        self._working_password = password
        self._auth_type = auth_type

        data: dict[str, Any] = {}
        model = ""
        firmware = ""
        hostname = ""
        mac = ""
        pools: list[dict[str, Any]] = []

        try:
            response = session.get(f"{self.base_url}/cgi-bin/miner_type.cgi", timeout=self.timeout)
            if response.status_code == 200:
                payload = _json_or_text(response)
                if isinstance(payload, dict):
                    model = str(payload.get("miner_type") or payload.get("minerType") or "").strip()
                    firmware = str(payload.get("fw_version") or payload.get("fwVersion") or "").strip()
        except requests.RequestException:
            pass

        try:
            response = session.get(f"{self.base_url}/cgi-bin/get_system_info.cgi", timeout=self.timeout)
            if response.status_code == 200:
                payload = _json_or_text(response)
                if isinstance(payload, dict):
                    hostname = str(payload.get("hostname") or "").strip()
                    mac = str(payload.get("macaddr") or payload.get("mac") or "").strip()
                    if not firmware:
                        firmware = str(payload.get("system_filesystem_version") or "").strip()
        except requests.RequestException:
            pass

        try:
            response = session.get(f"{self.base_url}/cgi-bin/get_miner_conf.cgi", timeout=self.timeout)
            if response.status_code == 200:
                payload = _json_or_text(response)
                if isinstance(payload, dict):
                    pools = self._normalise_pools(payload.get("pools"))
        except requests.RequestException:
            pass

        if not model:
            model = self._model_from_title(title) or "Antminer"

        health = self._read_health(session)
        return {
            "vendor": "antminer",
            "model": model,
            "firmware": firmware,
            "hostname": hostname,
            "mac": mac,
            "pools": pools,
            "control": True,
            "control_error": "",
            "api": "http-digest" if auth_type == "digest" else "http-basic",
            "title": title,
            "auth": {"username": self.username, "password": password},
            "hashrate_ths": health.get("hashrate_ths"),
            "temp_c": health.get("max_temp_c"),
            "health": health,
        }

    # ----------------------------------------------------------------- health

    def health(self) -> dict[str, Any]:
        """Read live telemetry without changing any miner settings."""

        try:
            session = self._ensure_auth()
        except Exception:
            session = None
        return self._read_health(session)

    def _read_health(self, session: requests.Session | None = None) -> dict[str, Any]:
        try:
            return self._health_from_cgminer()
        except Exception:
            pass
        if session is not None:
            try:
                return self._health_from_web(session)
            except Exception:
                pass
        return finalize({"hashrate_ths": None, "boards": [], "fans": []})

    def _health_from_cgminer(self) -> dict[str, Any]:
        stats = cgminer.query(self.ip, "stats", timeout=min(self.timeout, 4.0))
        summary_payload = {}
        try:
            summary_payload = cgminer.query(self.ip, "summary", timeout=min(self.timeout, 4.0))
        except Exception:
            pass
        if not isinstance(stats, dict):
            raise AntminerError("Antminer cgminer stats were not JSON.")
        entries = [item for item in stats.get("STATS") or [] if isinstance(item, dict)]
        if not entries:
            raise AntminerError("No Antminer stats returned.")
        primary = next(
            (
                entry
                for entry in entries
                if any(key.startswith("chain_acn") or key.startswith("temp") for key in entry)
            ),
            entries[0],
        )

        boards: list[dict[str, Any]] = []
        for slot in range(1, 17):
            acn = _as_float(primary.get(f"chain_acn{slot}"))
            rate = _as_float(primary.get(f"chain_rate{slot}"))
            chip_temp = _as_float(primary.get(f"temp{slot}"))
            board_temp = _as_float(primary.get(f"temp2_{slot}"))
            if acn is None and rate is None and chip_temp is None and board_temp is None:
                continue
            boards.append(
                make_board(
                    len(boards),
                    temp_c=board_temp,
                    chip_temp_c=chip_temp,
                    hashrate_ths=(rate / 1000.0) if rate is not None else None,
                    chips=acn,
                    hw_errors=primary.get(f"chain_hw{slot}"),
                )
            )
        if not boards:
            for slot in range(1, 5):
                chip_temp = _as_float(primary.get(f"temp{slot}"))
                board_temp = _as_float(primary.get(f"temp2_{slot}"))
                if chip_temp is not None or board_temp is not None:
                    boards.append(
                        make_board(
                            len(boards),
                            temp_c=board_temp,
                            chip_temp_c=chip_temp,
                        )
                    )

        fans: list[dict[str, Any]] = []
        for slot in range(1, 9):
            rpm = _as_float(primary.get(f"fan{slot}"))
            if rpm is not None and rpm > 0:
                fans.append(make_fan(len(fans), rpm=rpm))

        summary = {}
        if isinstance(summary_payload, dict):
            raw_summary = summary_payload.get("SUMMARY")
            if isinstance(raw_summary, list) and raw_summary:
                summary = raw_summary[0] if isinstance(raw_summary[0], dict) else {}
            elif isinstance(raw_summary, dict):
                summary = raw_summary

        ghs = _as_float(summary.get("GHS av") or summary.get("GHS 5s") or summary.get("GHS 1m"))
        if ghs is None:
            # Some firmware only reports MHS.
            mhs = _as_float(summary.get("MHS av") or summary.get("MHS 1m"))
            ghs = (mhs / 1000.0) if mhs is not None else None
        hashrate_ths = (ghs / 1000.0) if ghs is not None else None
        if not hashrate_ths:
            total = sum(_as_float(board.get("hashrate_ths")) or 0 for board in boards)
            hashrate_ths = total or None

        power_w = _as_float(
            summary.get("Power")
            or summary.get("power")
            or primary.get("Power")
            or primary.get("power")
        )
        uptime_s = _as_float(summary.get("Elapsed") or primary.get("Elapsed"))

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

    def _health_from_web(self, session: requests.Session) -> dict[str, Any]:
        stats_response = session.get(
            f"{self.base_url}/cgi-bin/miner_stats.cgi", timeout=self.timeout
        )
        summary_response = session.get(
            f"{self.base_url}/cgi-bin/miner_summary.cgi", timeout=self.timeout
        )
        stats = _json_or_text(stats_response) if stats_response.status_code == 200 else {}
        summary_payload = _json_or_text(summary_response) if summary_response.status_code == 200 else {}

        boards: list[dict[str, Any]] = []
        stats_entry = {}
        if isinstance(stats, dict):
            raw_stats = stats.get("STATS")
            if isinstance(raw_stats, list) and raw_stats and isinstance(raw_stats[0], dict):
                stats_entry = raw_stats[0]
        for chain in stats_entry.get("chain") or []:
            if not isinstance(chain, dict):
                continue
            pcb = [value for value in chain.get("temp_pcb") or [] if isinstance(value, (int, float)) and value]
            pic = [value for value in chain.get("temp_pic") or [] if isinstance(value, (int, float)) and value]
            boards.append(
                make_board(
                    int(chain.get("index", len(boards)) or len(boards)),
                    temp_c=(sum(pcb) / len(pcb)) if pcb else None,
                    chip_temp_c=max(pic) if pic else None,
                    # Stock web stats report GH/s.
                    hashrate_ths=(_as_float(chain.get("rate_real")) or 0) / 1000.0 or None,
                    chips=chain.get("asic_num"),
                )
            )
        fans = []
        for index, fan in enumerate(stats_entry.get("fans") or stats.get("fans") or []):
            if isinstance(fan, dict):
                fans.append(make_fan(index, rpm=fan.get("speed")))

        summary = {}
        if isinstance(summary_payload, dict):
            raw = summary_payload.get("SUMMARY")
            if isinstance(raw, list) and raw and isinstance(raw[0], dict):
                summary = raw[0]
            elif isinstance(raw, dict):
                summary = raw
        ghs = _as_float(summary.get("GHS av") or summary.get("GHS 5s"))
        hashrate_ths = (ghs / 1000.0) if ghs is not None else None
        health = {
            "hashrate_ths": round(hashrate_ths, 2) if hashrate_ths else None,
            "power_w": _as_float(summary.get("Power") or stats_entry.get("Power")) or None,
            "uptime_s": int(_as_float(summary.get("Elapsed")) or 0) or None,
            "boards": boards,
            "fans": fans,
            "source": "web",
        }
        return finalize(health)

    @staticmethod
    def _model_from_title(title: str) -> str:
        if not title:
            return ""
        # "AntMiner S19K Pro" / "Antminer S19k Pro configuration"
        match = re.search(r"(?:ant\s*miner|antminer)\s*[-:]?\s*([A-Za-z0-9+ ._-]+)", title, re.IGNORECASE)
        if not match:
            return ""
        value = match.group(1).strip(" -_")
        value = re.sub(r"\s+(configuration|login|web|home).*$", "", value, flags=re.IGNORECASE)
        return f"Antminer {value}".strip()

    @staticmethod
    def _normalise_pools(raw: Any) -> list[dict[str, Any]]:
        pools = []
        if not isinstance(raw, list):
            return pools
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            if not url and not item.get("user"):
                continue
            pools.append(
                {
                    "index": index,
                    "url": url,
                    "user": str(item.get("user") or "").strip(),
                    "status": "configured" if url else "empty",
                }
            )
        return pools

    def _ensure_auth(self) -> requests.Session:
        if self._working_password is not None:
            return self._session(self._working_password, self._auth_type or "digest")
        found = self._try_credentials()
        if found is None:
            raise AntminerError(
                "Login failed. Try the Antminer password 'toor' or 'root' (user root)."
            )
        session, password, auth_type = found
        self._working_password = password
        self._auth_type = auth_type
        return session

    def get_config(self) -> dict[str, Any]:
        session = self._ensure_auth()
        response = session.get(f"{self.base_url}/cgi-bin/get_miner_conf.cgi", timeout=self.timeout)
        if response.status_code == 401:
            self._working_password = None
            session = self._ensure_auth()
            response = session.get(f"{self.base_url}/cgi-bin/get_miner_conf.cgi", timeout=self.timeout)
        if response.status_code != 200:
            raise AntminerError(f"Could not read miner config (HTTP {response.status_code}).")
        payload = _json_or_text(response)
        if not isinstance(payload, dict):
            raise AntminerError("Miner returned an unexpected config response.")
        return payload

    def apply_pools(
        self,
        pool_url: str,
        worker: str,
        pool_password: str = "x",
    ) -> dict[str, Any]:
        """Write the same pool URL/worker to all three slots, preserving everything else."""

        config = self.get_config()
        pools = config.get("pools")
        if not isinstance(pools, list):
            pools = []
        while len(pools) < 3:
            pools.append({"url": "", "user": "", "pass": ""})

        for index in range(3):
            pools[index] = {"url": pool_url, "user": worker, "pass": pool_password}

        payload = {"pools": pools}
        session = self._ensure_auth()
        response = session.post(
            f"{self.base_url}/cgi-bin/set_miner_conf.cgi",
            json=payload,
            timeout=self.timeout,
        )
        if response.status_code == 401:
            self._working_password = None
            session = self._ensure_auth()
            response = session.post(
                f"{self.base_url}/cgi-bin/set_miner_conf.cgi",
                json=payload,
                timeout=self.timeout,
            )
        if response.status_code != 200:
            raise AntminerError(f"Miner rejected config update (HTTP {response.status_code}).")

        result = _json_or_text(response)
        if isinstance(result, dict):
            stats = str(result.get("stats") or "").lower()
            code = str(result.get("code") or "")
            if stats == "error" or (code and code not in {"M000", "M001"} and not code.startswith("M0")):
                message = result.get("msg") or result.get("message") or code or "unknown error"
                raise AntminerError(f"Miner rejected config update: {message}")

        # Best-effort verification. Some firmware applies the config
        # asynchronously, so a mismatch is reported as a warning, not failure.
        verification = "unverified"
        try:
            time.sleep(0.6)
            current = self.get_config()
            current_pools = current.get("pools") or []
            url_matches = 0
            full_matches = 0
            for item in current_pools[:3]:
                if not isinstance(item, dict):
                    continue
                if str(item.get("url") or "").strip() == pool_url:
                    url_matches += 1
                    if str(item.get("user") or "").strip() == worker:
                        full_matches += 1
            if full_matches == 3:
                verification = "verified"
            elif url_matches:
                verification = "url-verified"
            else:
                verification = "pending"
        except Exception:
            verification = "pending"

        return {
            "success": True,
            "message": "Pool update accepted on all 3 slots",
            "verification": verification,
        }
