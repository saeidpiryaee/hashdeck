"""Subnet discovery and miner probing."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from .antminer import AntminerClient, _looks_like_antminer
from .avalon import AvalonClient
from .innosilicon import InnosiliconClient
from .whatsminer import WhatsminerV2, WhatsminerV3

MAX_HOSTS = 4096
DEFAULT_TIMEOUT = 1.0
PORT_HTTP = 80
PORT_WM_V2 = 4028
PORT_WM_V3 = 4433
PORT_AVALON_REST = 8443


def _run_ip(args: list[str]) -> str:
    try:
        return subprocess.run(
            ["ip", *args],
            check=False,
            capture_output=True,
            text=True,
            timeout=3,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def get_interfaces() -> list[dict[str, Any]]:
    """Return local IPv4 interfaces and their CIDR, using the ip command."""

    result: list[dict[str, Any]] = []
    output = _run_ip(["-4", "-o", "addr", "show"])
    for line in output.splitlines():
        parts = line.split()
        if len(parts) < 4 or parts[2] != "inet":
            continue
        name = parts[1]
        if name == "lo":
            continue
        address = parts[3]
        try:
            interface = ipaddress.ip_interface(address)
        except ValueError:
            continue
        network = interface.network
        result.append(
            {
                "name": name,
                "ip": str(interface.ip),
                "prefix": network.prefixlen,
                "netmask": str(network.netmask),
                "cidr": str(network),
                "usable": max(0, network.num_addresses - 2),
            }
        )
    return result


_VIRTUAL_PREFIXES = (
    "lo",
    "tun",
    "tap",
    "docker",
    "veth",
    "virbr",
    "br-",
    "wg",
    "tailscale",
    "zt",
    "xray",
    "utun",
    "vmnet",
    "vboxnet",
    "ham",
)
_PHYSICAL_PREFIXES = ("wl", "wlan", "wlp", "eth", "en", "eno", "enp", "ens", "em")


def _interface_score(item: dict[str, Any], default_iface: str) -> int:
    name = str(item.get("name") or "").lower()
    score = 0
    if name.startswith(_VIRTUAL_PREFIXES):
        score -= 100
    if name.startswith("wl"):
        score += 60
    elif name.startswith("eth") or name.startswith("en"):
        score += 45
    elif name.startswith(_PHYSICAL_PREFIXES):
        score += 30
    if name == default_iface:
        score += 8
    try:
        address = ipaddress.ip_address(str(item.get("ip") or ""))
        if address.is_private:
            score += 15
    except ValueError:
        pass
    if int(item.get("prefix") or 0) == 24:
        score += 6
    elif int(item.get("prefix") or 0) < 8:
        score -= 5
    return score


def recommended_cidr(interfaces: list[dict[str, Any]]) -> str:
    """Pick the most plausible physical LAN interface for the default scan.

    Default routes often point at a VPN or proxy tunnel, so route preference
    alone is a poor choice. Physical Wi-Fi/Ethernet interfaces win; loops,
    tunnel, container and bridge interfaces are only used as a last resort.
    """

    if not interfaces:
        return "192.168.1.0/24"

    default_iface = ""
    route = _run_ip(["route", "get", "1.1.1.1"])
    tokens = route.split()
    if "dev" in tokens:
        index = tokens.index("dev")
        if index + 1 < len(tokens):
            default_iface = tokens[index + 1]

    candidates = [item for item in interfaces if not str(item.get("name") or "").lower().startswith(_VIRTUAL_PREFIXES)]
    pool = candidates or interfaces
    best = max(pool, key=lambda item: _interface_score(item, default_iface))
    return str(best["cidr"])


def _open_ports(ip: str, timeout: float) -> list[int]:
    """Check the miner ports one at a time.

    A nested thread pool here multiplied the scan's concurrency (hosts times
    ports) and overwhelmed small Wi-Fi networks, so live miners were missed.
    Sequential checks per host keep the real concurrency predictable.
    """

    open_ports: list[int] = []
    for port in (PORT_HTTP, PORT_WM_V2, PORT_WM_V3, PORT_AVALON_REST):
        try:
            with socket.create_connection((ip, port), timeout=timeout):
                open_ports.append(port)
        except OSError:
            continue
    return open_ports


def _http_title(ip: str, timeout: float = 2.0) -> str:
    try:
        client = AntminerClient(ip, timeout=timeout)
        return client.get_public_title()
    except Exception:
        return ""


_GENERIC_AUTH_TITLES = (
    "401",
    "403",
    "unauthorized",
    "authentication",
    "login",
    "sign in",
    "signin",
)
_OTHER_DEVICE_WORDS = (
    "router",
    "camera",
    "printer",
    "nas",
    "switch",
    "access point",
    "gateway",
    "modem",
)


def _looks_like_antminer_page(title: str) -> bool:
    """Decide whether an HTTP title could belong to an Antminer.

    Stock S19 firmware answers unauthenticated requests with a bare
    ``401 - Unauthorized`` page, so a generic auth title must not block the
    authenticated CGI probe.
    """

    lowered = (title or "").strip().lower()
    if not lowered:
        return True
    if _looks_like_antminer(lowered):
        return True
    return any(marker in lowered for marker in _GENERIC_AUTH_TITLES)


def _cgminer_command(ip: str, command: str, timeout: float = 3.0) -> dict[str, Any]:
    """Read from the cgminer-compatible API that stock Antminers expose on 4028."""

    payload = json.dumps({"command": command}).encode("utf-8")
    with socket.create_connection((ip, PORT_WM_V2), timeout=timeout) as sock:
        sock.settimeout(timeout)
        sock.sendall(payload)
        chunks = bytearray()
        while len(chunks) < 4 * 1024 * 1024:
            try:
                chunk = sock.recv(65536)
            except socket.timeout:
                break
            if not chunk:
                break
            chunks.extend(chunk)
            text = chunks.decode("utf-8", errors="replace").strip("\x00 \t\r\n")
            try:
                value = json.loads(text)
            except ValueError:
                continue
            if isinstance(value, dict):
                return value
    raise ValueError(f"No cgminer JSON response for {command}")


def _probe_antminer_cgminer(ip: str, title: str) -> dict[str, Any] | None:
    """Identify an Antminer through its cgminer API when HTTP login failed."""

    try:
        stats = _cgminer_command(ip, "stats")
    except Exception:
        return None

    entries = stats.get("STATS")
    if not isinstance(entries, list) or not entries:
        return None
    first = entries[0] if isinstance(entries[0], dict) else {}
    model = str(first.get("Type") or "").strip()
    looks_like = (
        "antminer" in model.lower()
        or bool(str(first.get("BMMiner") or "").strip())
        or any(
            isinstance(item, dict) and str(item.get("Name") or "") == "BTM_SOC"
            for item in entries
        )
    )
    if not looks_like:
        return None

    pools: list[dict[str, Any]] = []
    try:
        payload = _cgminer_command(ip, "pools")
        for index, item in enumerate(payload.get("POOLS") or []):
            if not isinstance(item, dict):
                continue
            url = str(item.get("URL") or "").strip()
            user = str(item.get("User") or "").strip()
            if not url and not user:
                continue
            pools.append(
                {
                    "index": index,
                    "url": url,
                    "user": user,
                    "status": str(item.get("Status") or "configured"),
                }
            )
    except Exception:
        pools = []

    return {
        "vendor": "antminer",
        "model": model or "Antminer",
        "firmware": "",
        "hostname": "",
        "mac": "",
        "pools": pools,
        "control": False,
        "control_error": (
            "Web UI login failed, but the miner answered on its cgminer API. "
            "Check the root password to enable changes."
        ),
        "api": "cgminer",
        "title": title,
        "warning": "Detected through the cgminer API; web login is required for writes.",
    }


def _probe_antminer(ip: str, credentials: dict[str, Any]) -> dict[str, Any] | None:
    ant = credentials.get("antminer") or {}
    client = AntminerClient(
        ip,
        username=str(ant.get("username") or "root"),
        password=str(ant.get("password") or "toor"),
        timeout=4.0,
    )
    return client.probe()


def _probe_whatsminer(ip: str, ports: set[int], credentials: dict[str, Any]) -> dict[str, Any] | None:
    wm = credentials.get("whatsminer") or {}
    account = str(wm.get("account") or "admin")
    password = str(wm.get("password") or "admin")
    records = []
    if PORT_WM_V2 in ports:
        try:
            record = WhatsminerV2(ip, password=password, timeout=4.0).probe()
            if record:
                records.append(record)
        except Exception:
            pass
    if PORT_WM_V3 in ports:
        try:
            record = WhatsminerV3(ip, account=account, password=password, timeout=4.0).probe()
            if record:
                records.append(record)
        except Exception:
            pass
    if not records:
        return None

    preferred = next((item for item in records if item.get("api") == "v3"), records[0])
    preferred["apis"] = {
        "v2": any(item.get("api") == "v2" for item in records),
        "v3": any(item.get("api") == "v3" for item in records),
    }
    for item in records:
        if item.get("model") and item.get("model") != "Whatsminer":
            preferred["model"] = item["model"]
            break
    if not preferred.get("pools"):
        preferred["pools"] = next((item.get("pools") for item in records if item.get("pools")), [])
    preferred["hashrate_ths"] = max((item.get("hashrate_ths") or 0 for item in records), default=0)
    preferred["temp_c"] = next((item.get("temp_c") for item in records if item.get("temp_c") is not None), None)
    return preferred


def _probe_avalon(ip: str, credentials: dict[str, Any]) -> dict[str, Any] | None:
    av = credentials.get("avalon") or {}
    client = AvalonClient(
        ip,
        username=str(av.get("username") or "admin"),
        password=str(av.get("password") or "admin"),
        timeout=3.5,
    )
    return client.probe()


def _probe_innosilicon(ip: str, credentials: dict[str, Any]) -> dict[str, Any] | None:
    inno = credentials.get("innosilicon") or {}
    client = InnosiliconClient(
        ip,
        username=str(inno.get("username") or "admin"),
        password=str(inno.get("password") or "admin"),
        timeout=3.5,
    )
    return client.probe()


def _probe_innosilicon_cgminer(ip: str) -> dict[str, Any] | None:
    """Identify older Innosilicon firmware that only exposes cgminer on 4028."""

    try:
        version = _cgminer_command(ip, "version")
        stats = _cgminer_command(ip, "stats")
    except Exception:
        return None
    text = json.dumps(version).lower() + json.dumps(stats).lower()
    if "innosilicon" not in text and "inno" not in text:
        return None
    model = ""
    entries = version.get("VERSION") if isinstance(version, dict) else None
    if isinstance(entries, list) and entries and isinstance(entries[0], dict):
        model = str(entries[0].get("Type") or entries[0].get("PROD") or "").strip()
    pools: list[dict[str, Any]] = []
    try:
        payload = _cgminer_command(ip, "pools")
        for index, item in enumerate(payload.get("POOLS") or []):
            if not isinstance(item, dict):
                continue
            url = str(item.get("URL") or "").strip()
            user = str(item.get("User") or "").strip()
            if url or user:
                pools.append(
                    {
                        "index": index,
                        "url": url,
                        "user": user,
                        "status": str(item.get("Status") or "configured"),
                    }
                )
    except Exception:
        pass
    return {
        "vendor": "innosilicon",
        "model": model or "Innosilicon",
        "firmware": "",
        "hostname": "",
        "mac": "",
        "pools": pools,
        "control": False,
        "control_error": (
            "This Innosilicon only exposes the legacy cgminer API. "
            "Pool writes need the web REST API on port 80."
        ),
        "api": "cgminer",
    }


def _safe(fn: Callable[..., dict[str, Any] | None], *args: Any) -> dict[str, Any] | None:
    try:
        return fn(*args)
    except Exception:
        return None


def probe_ip(ip: str, credentials: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Probe one IP, returning a single merged miner record."""

    credentials = credentials or {}
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return None
    if address.version != 4:
        return None

    ports_list = _open_ports(ip, DEFAULT_TIMEOUT)
    if not ports_list:
        return None
    ports = set(ports_list)

    title = ""
    if PORT_HTTP in ports:
        title = _http_title(ip)
    lowered = title.lower()

    looks_antminer = _looks_like_antminer_page(title)
    looks_whatsminer = "whatsminer" in lowered or "microbt" in lowered
    looks_avalon = "avalon" in lowered or "canaan" in lowered
    looks_innosilicon = "innosilicon" in lowered or "inno" in lowered
    likely_other = any(word in lowered for word in _OTHER_DEVICE_WORDS)
    unlabelled = not (looks_whatsminer or looks_avalon or looks_innosilicon)

    record: dict[str, Any] | None = None

    # Brand-specific hints first: this keeps a full subnet sweep quick.
    if record is None and PORT_HTTP in ports and looks_innosilicon:
        record = _safe(_probe_innosilicon, ip, credentials)
    if record is None and PORT_HTTP in ports and looks_antminer and not likely_other:
        record = _safe(_probe_antminer, ip, credentials)
    if record is None and (PORT_WM_V3 in ports or looks_whatsminer):
        record = _safe(_probe_whatsminer, ip, ports, credentials)
    if record is None and (PORT_AVALON_REST in ports or looks_avalon):
        record = _safe(_probe_avalon, ip, credentials)
    if record is None and PORT_HTTP in ports and unlabelled:
        record = _safe(_probe_innosilicon, ip, credentials)
    if record is None and PORT_WM_V2 in ports:
        record = _safe(_probe_avalon, ip, credentials)
    if record is None and PORT_WM_V2 in ports:
        record = _safe(_probe_antminer_cgminer, ip, title)
    if record is None and PORT_WM_V2 in ports:
        record = _safe(_probe_innosilicon_cgminer, ip)
    if record is None and (PORT_WM_V2 in ports or PORT_WM_V3 in ports):
        record = _safe(_probe_whatsminer, ip, ports, credentials)

    if record is None:
        return None

    record["ip"] = ip
    record["last_seen"] = time.time()
    record["online"] = True
    record["title"] = title or record.get("title", "")
    if not record.get("model"):
        record["model"] = {
            "antminer": "Antminer",
            "whatsminer": "Whatsminer",
            "avalon": "AvalonMiner",
            "innosilicon": "Innosilicon",
        }.get(record.get("vendor"), "Miner")
    if record.get("control"):
        record["control_error"] = record.get("control_error", "")
    return record


def _expand(cidr: str) -> list[str]:
    try:
        network = ipaddress.ip_network(cidr, strict=False)
    except ValueError as exc:
        raise ValueError("Enter a valid IPv4 subnet, for example 192.168.1.0/24.") from exc
    if network.version != 4:
        raise ValueError("Only IPv4 subnets are supported.")
    if network.num_addresses > MAX_HOSTS + 2:
        raise ValueError(
            f"That subnet contains {network.num_addresses} addresses. "
            f"Use a range of {MAX_HOSTS} or fewer addresses (for example a /20 or smaller)."
        )
    return [str(host) for host in network.hosts()]


def scan_network(
    cidr: str,
    credentials: dict[str, Any] | None = None,
    progress: Callable[[int, int, list[dict[str, Any]]], None] | None = None,
    concurrency: int = 64,
) -> list[dict[str, Any]]:
    """Scan a subnet and return all detected miners.

    This is a synchronous wrapper intended for a background worker thread.
    """

    hosts = _expand(cidr)
    credentials = credentials or {}
    total = len(hosts)
    found: list[dict[str, Any]] = []
    scanned = 0
    lock = __import__("threading").Lock()

    def work(ip: str) -> dict[str, Any] | None:
        try:
            return probe_ip(ip, credentials)
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=max(1, min(concurrency, 128))) as pool:
        futures = {pool.submit(work, ip): ip for ip in hosts}
        for future in __import__("concurrent.futures").futures.as_completed(futures):
            record = future.result()
            with lock:
                scanned += 1
                if record:
                    found.append(record)
                if progress:
                    progress(scanned, total, sorted(found, key=lambda item: ipaddress.ip_address(item["ip"])))
    found.sort(key=lambda item: ipaddress.ip_address(item["ip"]))
    return found


async def _scan_async(*args: Any, **kwargs: Any) -> list[dict[str, Any]]:
    # Placeholder for a future fully-async scanner. Keeping the public sync
    # entrypoint above makes the Flask worker code simple and predictable.
    return scan_network(*args, **kwargs)
