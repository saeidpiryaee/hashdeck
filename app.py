"""HashDeck - local Antminer / Whatsminer fleet controller."""

from __future__ import annotations

import copy
import logging
import os
import socket
import sys
import threading
import time
import uuid
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, render_template, request

from minerlib.antminer import AntminerClient, AntminerError
from minerlib.avalon import AvalonClient, AvalonError
from minerlib.common import (
    normalise_pool_url,
    plan_worker_names,
    public_miner,
    validate_pool_password,
    validate_worker,
)
from minerlib.innosilicon import InnosiliconClient, InnosiliconError
from minerlib.scan import get_interfaces, probe_ip, recommended_cidr, scan_network
from minerlib.whatsminer import PERMISSION_MESSAGE, WhatsminerError, WhatsminerV2, WhatsminerV3
from minerlib.whatsminer_web import WhatsminerWeb

APP_VERSION = "1.1.1"

if getattr(sys, "frozen", False):  # PyInstaller one-file build
    BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
else:
    BASE_DIR = Path(__file__).resolve().parent
app = Flask(
    __name__,
    static_folder=str(BASE_DIR / "static"),
    template_folder=str(BASE_DIR / "templates"),
)
app.config["JSON_SORT_KEYS"] = False
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

STATE_LOCK = threading.RLock()
JOBS_LOCK = threading.RLock()
STATE: dict[str, Any] = {
    "miners": {},
    "last_scan": None,
    "cidr": None,
    "scan_job": None,
}
JOBS: dict[str, dict[str, Any]] = {}


# ---------------------------------------------------------------------------
# Job helpers
# ---------------------------------------------------------------------------


def _new_job(kind: str, total: int = 0) -> dict[str, Any]:
    job_id = uuid.uuid4().hex[:12]
    job = {
        "id": job_id,
        "kind": kind,
        "status": "running",
        "total": total,
        "done": 0,
        "progress": 0,
        "found": 0,
        "results": [],
        "miners": [],
        "error": "",
        "created_at": time.time(),
        "updated_at": time.time(),
    }
    with JOBS_LOCK:
        JOBS[job_id] = job
        # Keep memory bounded for long-running sessions.
        if len(JOBS) > 50:
            stale = sorted(JOBS.values(), key=lambda item: item["created_at"])[: len(JOBS) - 50]
            for item in stale:
                JOBS.pop(item["id"], None)
    return job


def _update_job(job_id: str, **fields: Any) -> None:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return
        job.update(fields)
        job["updated_at"] = time.time()
        total = job.get("total") or 0
        done = job.get("done") or 0
        job["progress"] = round((done / total) * 100, 1) if total else 0


def _job_snapshot(job_id: str) -> dict[str, Any] | None:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        return copy.deepcopy(job) if job else None


def _append_job_result(job_id: str, result: dict[str, Any]) -> None:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return
        job["results"].append(result)
        job["done"] = len(job["results"])
        total = job.get("total") or 0
        job["progress"] = round((job["done"] / total) * 100, 1) if total else 0
        job["updated_at"] = time.time()


# ---------------------------------------------------------------------------
# Request helpers
# ---------------------------------------------------------------------------


def _credentials(body: dict[str, Any]) -> dict[str, Any]:
    raw = body.get("credentials") or {}
    ant = raw.get("antminer") or {}
    wm = raw.get("whatsminer") or {}
    av = raw.get("avalon") or {}
    inno = raw.get("innosilicon") or {}
    return {
        "antminer": {
            "username": str(ant.get("username") or "root"),
            "password": str(ant.get("password") or "toor"),
        },
        "whatsminer": {
            "account": str(wm.get("account") or "admin"),
            "password": str(wm.get("password") or "admin"),
        },
        "avalon": {
            "username": str(av.get("username") or "admin"),
            "password": str(av.get("password") or "admin"),
        },
        "innosilicon": {
            "username": str(inno.get("username") or "admin"),
            "password": str(inno.get("password") or "admin"),
        },
    }


def _friendly_error(exc: Exception) -> str:
    message = str(exc).strip() or exc.__class__.__name__
    if isinstance(exc, (AntminerError, WhatsminerError, AvalonError, InnosiliconError)):
        return message
    return f"{exc.__class__.__name__}: {message}"


def _select_targets(vendor: str, ips: list[str]) -> list[dict[str, Any]]:
    with STATE_LOCK:
        records = [
            copy.deepcopy(STATE["miners"][ip])
            for ip in ips
            if ip in STATE["miners"] and STATE["miners"][ip].get("vendor") == vendor
        ]
    records.sort(key=_ip_sort_key)
    return records


def _public_record(ip: str, record: dict[str, Any]) -> dict[str, Any]:
    """Serialise a state record, guaranteeing the map key is present as ip."""

    public = public_miner(record)
    public.setdefault("ip", ip)
    return public


def _state_snapshot() -> list[dict[str, Any]]:
    with STATE_LOCK:
        records = [_public_record(ip, record) for ip, record in STATE["miners"].items()]
    records.sort(key=_ip_sort_key)
    return records


def _ip_sort_key(record: dict[str, Any]) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in str(record.get("ip") or "").split("."))
    except (TypeError, ValueError):
        return (999, 999, 999, 999)


# ---------------------------------------------------------------------------
# Scanner worker
# ---------------------------------------------------------------------------


def _scan_worker(job_id: str, cidr: str, credentials: dict[str, Any]) -> None:
    def progress(done: int, total: int, found: list[dict[str, Any]]) -> None:
        _update_job(job_id, done=done, total=total, found=len(found))

    try:
        miners = scan_network(cidr, credentials=credentials, progress=progress, concurrency=32)
        serialised = [public_miner(record) for record in miners]
        with STATE_LOCK:
            STATE["miners"] = {record["ip"]: record for record in miners}
            STATE["last_scan"] = time.time()
            STATE["cidr"] = cidr
        _update_job(
            job_id,
            status="complete",
            done=len(miners) if not miners else _job_snapshot(job_id)["total"],
            progress=100,
            found=len(miners),
            miners=serialised,
        )
        with STATE_LOCK:
            if STATE.get("scan_job") == job_id:
                STATE["scan_job"] = None
    except Exception as exc:  # noqa: BLE001 - surfaced to the UI
        logging.exception("Scan failed")
        _update_job(job_id, status="error", error=_friendly_error(exc))
        with STATE_LOCK:
            if STATE.get("scan_job") == job_id:
                STATE["scan_job"] = None


# ---------------------------------------------------------------------------
# Refresh worker
# ---------------------------------------------------------------------------


def _refresh_worker(job_id: str, ips: list[str], credentials: dict[str, Any]) -> None:
    try:
        with ThreadPoolExecutor(max_workers=min(12, max(1, len(ips)))) as pool:
            futures = {pool.submit(probe_ip, ip, credentials): ip for ip in ips}
            for future in as_completed(futures):
                ip = futures[future]
                try:
                    record = future.result()
                except Exception as exc:  # noqa: BLE001
                    record = None
                    error = _friendly_error(exc)
                else:
                    error = ""
                if record:
                    with STATE_LOCK:
                        STATE["miners"][ip] = record
                    result = {
                        "ip": ip,
                        "ok": True,
                        "message": "Refreshed",
                        "miner": public_miner(record),
                    }
                else:
                    with STATE_LOCK:
                        existing = STATE["miners"].get(ip)
                        if existing:
                            existing = copy.deepcopy(existing)
                            existing["online"] = False
                            existing["control"] = False
                            existing["control_error"] = error or "Miner did not respond"
                            STATE["miners"][ip] = existing
                    result = {
                        "ip": ip,
                        "ok": False,
                        "message": error or "Miner did not respond",
                    }
                _append_job_result(job_id, result)
        _update_job(job_id, status="complete", progress=100, miners=_state_snapshot())
    except Exception as exc:  # noqa: BLE001
        logging.exception("Refresh failed")
        _update_job(job_id, status="error", error=_friendly_error(exc))


# ---------------------------------------------------------------------------
# Health monitoring
# ---------------------------------------------------------------------------


def _health_for(record: dict[str, Any], credentials: dict[str, Any]) -> dict[str, Any]:
    ip = record["ip"]
    vendor = record.get("vendor")
    if vendor == "antminer":
        client = AntminerClient(
            ip,
            username=credentials["antminer"]["username"],
            password=credentials["antminer"]["password"],
            timeout=5.0,
        )
        return client.health()
    if vendor == "whatsminer":
        apis = record.get("apis") or {}
        prefer_v3 = bool(apis.get("v3")) or record.get("api") == "v3"
        clients = []
        if prefer_v3:
            clients.append(
                WhatsminerV3(
                    ip,
                    account=credentials["whatsminer"]["account"],
                    password=credentials["whatsminer"]["password"],
                    timeout=5.0,
                )
            )
        clients.append(
            WhatsminerV2(
                ip,
                password=credentials["whatsminer"]["password"],
                timeout=5.0,
            )
        )
        if not prefer_v3:
            clients.append(
                WhatsminerV3(
                    ip,
                    account=credentials["whatsminer"]["account"],
                    password=credentials["whatsminer"]["password"],
                    timeout=5.0,
                )
            )
        last_error: Exception | None = None
        health: dict[str, Any] = {}
        for client in clients:
            try:
                health = client.health()
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                continue
            if health.get("hashrate_ths") is not None or health.get("boards"):
                return health
        if last_error:
            raise last_error
        return health
    if vendor == "avalon":
        return AvalonClient(
            ip,
            username=credentials["avalon"]["username"],
            password=credentials["avalon"]["password"],
            timeout=5.0,
        ).health()
    if vendor == "innosilicon":
        return InnosiliconClient(
            ip,
            username=credentials["innosilicon"]["username"],
            password=credentials["innosilicon"]["password"],
            timeout=5.0,
        ).health()
    raise ValueError(f"No health reader for {vendor or 'this miner'}.")


@app.post("/api/monitor")
def monitor():
    """Refresh telemetry only — fast enough for a 30-second auto-refresh loop."""

    body = request.get_json(silent=True) or {}
    ips = body.get("ips")
    if not isinstance(ips, list) or not ips:
        return jsonify({"error": "Select at least one miner to monitor."}), 400
    ips = [str(ip) for ip in ips[:500]]
    credentials = _credentials(body)

    with STATE_LOCK:
        records = [
            copy.deepcopy(STATE["miners"][ip])
            for ip in ips
            if ip in STATE["miners"] and STATE["miners"][ip].get("online", True)
        ]
    if not records:
        return jsonify({"error": "No online miners to monitor."}), 400

    updated: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    def work(record: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None, str]:
        try:
            health = _health_for(record, credentials)
            return record, health, ""
        except Exception as exc:  # noqa: BLE001
            return record, None, _friendly_error(exc)

    with ThreadPoolExecutor(max_workers=min(12, len(records))) as pool:
        futures = [pool.submit(work, record) for record in records]
        for future in as_completed(futures):
            record, health, error = future.result()
            ip = record["ip"]
            if health is None:
                errors.append({"ip": ip, "message": error or "No telemetry returned"})
                with STATE_LOCK:
                    current = STATE["miners"].get(ip)
                    if current:
                        current["health_error"] = error or "No telemetry returned"
                continue
            with STATE_LOCK:
                current = STATE["miners"].get(ip)
                if current:
                    current["health"] = health
                    current["health_error"] = ""
                    current["hashrate_ths"] = health.get("hashrate_ths")
                    current["temp_c"] = health.get("max_temp_c")
                    current["last_health_at"] = health.get("updated_at")
                    current["online"] = True
                    updated.append(public_miner(current))

    return jsonify(
        {
            "updated_at": time.time(),
            "miners": updated,
            "errors": errors,
        }
    )


# ---------------------------------------------------------------------------
# Apply worker
# ---------------------------------------------------------------------------


def _whatsminer_pools_confirmed(
    record: dict[str, Any],
    credentials: dict[str, Any],
    pool_url: str,
    worker: str,
    timeout: float = 45.0,
) -> bool:
    """Poll a Whatsminer until its API reports the requested three pools."""

    ip = record["ip"]
    apis = record.get("apis") or {}
    prefer_v3 = bool(apis.get("v3")) or record.get("api") == "v3"
    whatsminer_credentials = credentials["whatsminer"]
    deadline = time.monotonic() + timeout
    while True:
        pools: list[dict[str, Any]] = []
        if prefer_v3:
            try:
                pools = WhatsminerV3(
                    ip,
                    account=whatsminer_credentials["account"],
                    password=whatsminer_credentials["password"],
                    timeout=5.0,
                ).read_pools()
            except Exception:
                pools = []
        if not pools:
            try:
                pools = WhatsminerV2(
                    ip,
                    password=whatsminer_credentials["password"],
                    timeout=5.0,
                ).read_pools()
            except Exception:
                pools = []
        if len(pools) >= 3 and all(
            str(pool.get("url") or "").strip() == pool_url
            and str(pool.get("user") or "").strip() == worker
            for pool in pools[:3]
        ):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.75)


def _whatsminer_write_blocked(message: str) -> bool:
    """Return True when an API write was refused or silently ignored.

    A denied write and a write that returns success but leaves the live pools
    unchanged both mean the API path is not usable, so the LuCI fallback is
    worth trying in either case.
    """

    return PERMISSION_MESSAGE in message or "still reports different pools" in message


def _apply_one(
    record: dict[str, Any],
    vendor: str,
    pool_url: str,
    worker: str,
    pool_password: str,
    credentials: dict[str, Any],
) -> dict[str, Any]:
    ip = record["ip"]

    if vendor == "antminer":
        client = AntminerClient(
            ip,
            username=credentials["antminer"]["username"],
            password=credentials["antminer"]["password"],
            timeout=6.0,
        )
        result = client.apply_pools(
            pool_url=pool_url,
            worker=worker,
            pool_password=pool_password,
        )
        return {
            "ip": ip,
            "ok": True,
            "message": result.get("message", "Pool update accepted"),
            "verification": result.get("verification", "unverified"),
            "worker": worker,
            "pool_url": pool_url,
            "slots": 3,
        }

    if vendor == "avalon":
        client = AvalonClient(
            ip,
            username=credentials["avalon"]["username"],
            password=credentials["avalon"]["password"],
            timeout=6.0,
        )
        result = client.apply_pools(
            pool_url=pool_url,
            worker=worker,
            pool_password=pool_password,
        )
        return {
            "ip": ip,
            "ok": True,
            "message": result.get("message", "Avalon pool update confirmed"),
            "verification": result.get("verification", "confirmed"),
            "worker": worker,
            "pool_url": pool_url,
            "slots": 3,
            "api": result.get("api", "cgminer"),
        }

    if vendor == "innosilicon":
        client = InnosiliconClient(
            ip,
            username=credentials["innosilicon"]["username"],
            password=credentials["innosilicon"]["password"],
            timeout=6.0,
        )
        result = client.apply_pools(
            pool_url=pool_url,
            worker=worker,
            pool_password=pool_password,
        )
        return {
            "ip": ip,
            "ok": True,
            "message": result.get("message", "Innosilicon pool update confirmed"),
            "verification": result.get("verification", "confirmed"),
            "worker": worker,
            "pool_url": pool_url,
            "slots": 3,
            "api": result.get("api", "web"),
        }

    apis = record.get("apis") or {}
    has_v3 = bool(apis.get("v3")) or record.get("api") == "v3"
    has_v2 = bool(apis.get("v2")) or record.get("api") == "v2"
    if not has_v3 and not has_v2:
        has_v3 = True
        has_v2 = True

    errors: list[str] = []
    # Prefer API v3 for newer firmware. If it is unavailable/denied, fall back
    # to the legacy 4028 API.
    if has_v3:
        try:
            client = WhatsminerV3(
                ip,
                account=credentials["whatsminer"]["account"],
                password=credentials["whatsminer"]["password"],
                timeout=6.0,
            )
            result = client.apply_pools(
                pool_url=pool_url,
                worker=worker,
                pool_password=pool_password,
            )
            return {
                "ip": ip,
                "ok": True,
                "message": result.get("message", "Pool update accepted"),
                "verification": result.get("verification", "accepted"),
                "worker": worker,
                "pool_url": pool_url,
                "slots": 3,
                "api": "v3",
            }
        except Exception as exc:  # noqa: BLE001
            errors.append(_friendly_error(exc))

    if has_v2:
        try:
            client = WhatsminerV2(
                ip,
                password=credentials["whatsminer"]["password"],
                timeout=6.0,
            )
            result = client.apply_pools(
                pool_url=pool_url,
                worker=worker,
                pool_password=pool_password,
            )
            return {
                "ip": ip,
                "ok": True,
                "message": result.get("message", "Pool update accepted"),
                "verification": result.get("verification", "accepted"),
                "worker": worker,
                "pool_url": pool_url,
                "slots": 3,
                "api": "v2",
            }
        except Exception as exc:  # noqa: BLE001
            errors.append(_friendly_error(exc))

    if any(_whatsminer_write_blocked(message) for message in errors):
        web_error = ""
        try:
            WhatsminerWeb(
                ip,
                account=credentials["whatsminer"]["account"],
                password=credentials["whatsminer"]["password"],
                timeout=12.0,
            ).apply_pools(pool_url, worker, pool_password)
        except Exception as exc:  # noqa: BLE001
            web_error = _friendly_error(exc)
        else:
            if _whatsminer_pools_confirmed(record, credentials, pool_url, worker):
                return {
                    "ip": ip,
                    "ok": True,
                    "message": (
                        "API writes are disabled, so the update was applied through "
                        "the miner web UI and confirmed on all 3 slots"
                    ),
                    "verification": "confirmed",
                    "worker": worker,
                    "pool_url": pool_url,
                    "slots": 3,
                    "api": "web",
                }
            web_error = (
                "the web UI saved the pools but the change was not visible after "
                "waiting; re-scan and check the miner"
            )
        raise WhatsminerError(
            PERMISSION_MESSAGE
            + (f" Web-UI fallback also failed: {web_error}" if web_error else "")
        )
    raise WhatsminerError(errors[-1] if errors else "No supported Whatsminer control API responded.")


def _apply_worker(job_id: str, payload: dict[str, Any]) -> None:
    vendor = payload["vendor"]
    records = _select_targets(vendor, payload["ips"])
    pool_url = payload["pool_url"]
    pool_password = payload["pool_password"]
    credentials = payload["credentials"]

    try:
        workers = plan_worker_names(payload["worker"], records, payload["worker_start"])
    except ValueError as exc:
        _update_job(job_id, status="error", error=str(exc))
        return

    try:
        with ThreadPoolExecutor(max_workers=min(8, max(1, len(records)))) as pool:
            futures = {
                pool.submit(
                    _apply_one,
                    record,
                    vendor,
                    pool_url,
                    workers[record["ip"]],
                    pool_password,
                    credentials,
                ): record
                for record in records
            }
            for future in as_completed(futures):
                record = futures[future]
                try:
                    result = future.result()
                except Exception as exc:  # noqa: BLE001
                    result = {
                        "ip": record["ip"],
                        "ok": False,
                        "message": _friendly_error(exc),
                    }
                if result.get("ok"):
                    with STATE_LOCK:
                        current = STATE["miners"].get(record["ip"])
                        if current:
                            pools = copy.deepcopy(current.get("pools") or [])
                            while len(pools) < 3:
                                pools.append({"url": "", "user": "", "status": "empty"})
                            for index in range(3):
                                pools[index] = {
                                    "index": index,
                                    "url": pool_url,
                                    "user": result.get("worker", ""),
                                    "status": "configured",
                                }
                            current["pools"] = pools
                            current["last_seen"] = time.time()
                            current["last_applied"] = time.time()
                _append_job_result(job_id, result)
        _update_job(job_id, status="complete", progress=100, miners=_state_snapshot())
    except Exception as exc:  # noqa: BLE001
        logging.exception("Apply job failed")
        _update_job(job_id, status="error", error=_friendly_error(exc))


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.after_request
def _headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/health")
def health():
    return jsonify({"ok": True, "version": APP_VERSION})


def _stop_process() -> None:
    """Exit the local server. Kept separate so tests can replace it."""

    os._exit(0)


@app.post("/api/quit")
def quit_app():
    """Stop the local dashboard.

    The packaged builds have no console window, so this is the friendly way
    to close HashDeck on Windows, macOS and Linux. Miners keep hashing.
    """

    if request.remote_addr not in {"127.0.0.1", "::1", "::ffff:127.0.0.1"}:
        return jsonify({"ok": False, "error": "Only local requests can stop HashDeck."}), 403
    # Requiring JSON makes browsers send a CORS preflight, so a random website
    # cannot shut down the dashboard with a simple form post.
    if not request.is_json:
        return jsonify({"ok": False, "error": "Send an empty JSON object."}), 415
    threading.Timer(0.4, _stop_process).start()
    return jsonify({"ok": True, "message": "HashDeck is shutting down."})


@app.get("/api/network")
def network():
    interfaces = get_interfaces()
    return jsonify(
        {
            "interfaces": interfaces,
            "recommended_cidr": recommended_cidr(interfaces),
            "max_hosts": 4096,
        }
    )


@app.get("/api/miners")
def miners():
    with STATE_LOCK:
        last_scan = STATE.get("last_scan")
        cidr = STATE.get("cidr")
    return jsonify({"miners": _state_snapshot(), "last_scan": last_scan, "cidr": cidr})


@app.post("/api/scan")
def scan():
    body = request.get_json(silent=True) or {}
    cidr = str(body.get("cidr") or "").strip()
    if not cidr:
        return jsonify({"error": "Enter a subnet in CIDR form."}), 400
    with STATE_LOCK:
        active = STATE.get("scan_job")
    if active:
        job = _job_snapshot(active)
        if job and job.get("status") == "running":
            return jsonify({"error": "A scan is already running.", "job_id": active}), 409
    credentials = _credentials(body)
    job = _new_job("scan")
    with STATE_LOCK:
        STATE["scan_job"] = job["id"]
    thread = threading.Thread(
        target=_scan_worker,
        args=(job["id"], cidr, credentials),
        daemon=True,
        name=f"scan-{job['id']}",
    )
    thread.start()
    return jsonify({"job_id": job["id"]}), 202


@app.get("/api/jobs/<job_id>")
def job(job_id: str):
    snapshot = _job_snapshot(job_id)
    if snapshot is None:
        return jsonify({"error": "Job not found."}), 404
    return jsonify(snapshot)


@app.post("/api/refresh")
def refresh():
    body = request.get_json(silent=True) or {}
    ips = body.get("ips")
    if not isinstance(ips, list) or not ips:
        return jsonify({"error": "Select at least one miner to refresh."}), 400
    ips = [str(ip) for ip in ips[:1000]]
    credentials = _credentials(body)
    job = _new_job("refresh", total=len(ips))
    thread = threading.Thread(
        target=_refresh_worker,
        args=(job["id"], ips, credentials),
        daemon=True,
        name=f"refresh-{job['id']}",
    )
    thread.start()
    return jsonify({"job_id": job["id"]}), 202


def _validate_apply_body(body: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    vendor = str(body.get("vendor") or "").strip().lower()
    if vendor not in {"antminer", "whatsminer", "avalon", "innosilicon"}:
        return None, "Choose a supported miner brand."
    ips = body.get("ips")
    if not isinstance(ips, list) or not ips:
        return None, "Select at least one miner."
    ips = [str(ip) for ip in ips[:1000]]
    try:
        pool_url = normalise_pool_url(str(body.get("pool_url") or ""))
        pool_password = validate_pool_password(str(body.get("pool_password") or "x"))
        worker = validate_worker(str(body.get("worker") or ""))
        raw_start = body.get("worker_start")
        worker_start = 1 if raw_start in (None, "") else int(raw_start)
    except (TypeError, ValueError) as exc:
        return None, str(exc) or "Start number must be a whole number."
    if worker_start < 0 or worker_start > 1_000_000:
        return None, "Start number must be between 0 and 1,000,000."
    records = _select_targets(vendor, ips)
    if not records:
        return None, f"No selected {vendor} miners were found in the current scan."
    try:
        plan_worker_names(worker, records, worker_start)
    except ValueError as exc:
        return None, str(exc)
    return {
        "vendor": vendor,
        "ips": [record["ip"] for record in records],
        "pool_url": pool_url,
        "worker": worker,
        "worker_start": worker_start,
        "pool_password": pool_password,
        "credentials": _credentials(body),
    }, ""


@app.post("/api/apply")
def apply():
    body = request.get_json(silent=True) or {}
    payload, error = _validate_apply_body(body)
    if not payload:
        return jsonify({"error": error}), 400
    job = _new_job("apply", total=len(payload["ips"]))
    thread = threading.Thread(
        target=_apply_worker,
        args=(job["id"], payload),
        daemon=True,
        name=f"apply-{job['id']}",
    )
    thread.start()
    return jsonify({"job_id": job["id"], "count": len(payload["ips"])}), 202


@app.get("/api/export")
def export():
    with STATE_LOCK:
        last_scan = STATE.get("last_scan")
        cidr = STATE.get("cidr")
    return jsonify(
        {
            "app": "HashDeck",
            "exported_at": time.time(),
            "cidr": cidr,
            "last_scan": last_scan,
            "miners": _state_snapshot(),
        }
    )


def _port_in_use(host: str, port: int) -> bool:
    """Return True when something is already listening on host:port."""

    probe_host = "127.0.0.1" if host in {"0.0.0.0", "::", ""} else host
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.5)
            return probe.connect_ex((probe_host, port)) == 0
    except OSError:
        return False


if __name__ == "__main__":
    host = os.environ.get("HASHDECK_HOST", "127.0.0.1")
    port = int(os.environ.get("HASHDECK_PORT", "8787"))
    url = f"http://{host}:{port}"
    if _port_in_use(host, port):
        message = (
            f"\n  Cannot start: {url} is already in use by another process.\n"
            "  This is often an older HashDeck still running with stale code.\n"
            f"  Find it with:  ss -ltnp 'sport = :{port}'\n"
            "  Stop it, or start this copy on another port:\n"
            f"      HASHDECK_PORT=8788 ./run.sh\n"
        )
        # A double-clicked desktop build has no console to read, so just show
        # the copy that is already serving the app.
        if getattr(sys, "frozen", False):
            webbrowser.open(url)
            raise SystemExit(0)
        print(message)
        raise SystemExit(1)
    print(f"\n  HashDeck is running at {url}\n  Press Ctrl+C to stop.\n")
    if os.environ.get("HASHDECK_NO_BROWSER") != "1":
        threading.Timer(0.9, lambda: webbrowser.open(url)).start()
    app.run(host=host, port=port, debug=False, threaded=True)
