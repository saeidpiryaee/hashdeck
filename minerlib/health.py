"""Normalised health records shared by every miner brand.

The UI does not need to know how each vendor reports telemetry. Every client
returns the same shape:

``hashrate_ths``
    Current total hash rate in TH/s.
``boards``
    One entry per hash board (temperature, chip temperature, hash rate …).
``fans``
    One entry per fan (RPM or percentage).
``power_w`` / ``uptime_s``
    Input power in watts and uptime in seconds when reported.
``max_temp_c`` / ``avg_temp_c`` / ``status`` / ``alerts``
    Values computed by :func:`finalize`.
"""

from __future__ import annotations

import time
from typing import Any, Iterable

TEMP_WARN_C = 80.0
TEMP_HOT_C = 90.0
BOARD_WARN_C = 70.0
BOARD_HOT_C = 82.0

LEVEL_ORDER = {"ok": 0, "info": 1, "warn": 2, "critical": 3, "unknown": 0}


def _number(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return number


def make_board(
    index: int,
    *,
    temp_c: Any = None,
    chip_temp_c: Any = None,
    hashrate_ths: Any = None,
    chips: Any = None,
    hw_errors: Any = None,
    status: str = "",
) -> dict[str, Any]:
    """Build one hash-board entry, omitting values the miner did not report."""

    board: dict[str, Any] = {"index": int(index)}
    temp = _number(temp_c)
    chip = _number(chip_temp_c)
    hashrate = _number(hashrate_ths)
    chip_count = _number(chips)
    errors = _number(hw_errors)
    if temp is not None and temp > 0:
        board["temp_c"] = round(temp, 1)
    if chip is not None and chip > 0:
        board["chip_temp_c"] = round(chip, 1)
    if hashrate is not None:
        board["hashrate_ths"] = round(hashrate, 2)
    if chip_count is not None:
        board["chips"] = int(chip_count)
    if errors is not None:
        board["hw_errors"] = int(errors)
    if status:
        board["status"] = status
    return board


def make_fan(index: int, *, rpm: Any = None, percent: Any = None) -> dict[str, Any]:
    fan: dict[str, Any] = {"index": int(index)}
    speed = _number(rpm)
    ratio = _number(percent)
    if speed is not None and speed > 0:
        fan["rpm"] = int(round(speed))
    if ratio is not None and ratio >= 0:
        fan["percent"] = int(round(ratio))
    return fan


def _board_temperature(board: dict[str, Any]) -> tuple[float | None, bool]:
    """Return the best temperature for a board and whether it is a chip temp."""

    chip = _number(board.get("chip_temp_c"))
    if chip is not None and chip > 0:
        return chip, True
    temp = _number(board.get("temp_c"))
    if temp is not None and temp > 0:
        return temp, False
    return None, False


def finalize(
    health: dict[str, Any] | None,
    *,
    warn_c: float = TEMP_WARN_C,
    hot_c: float = TEMP_HOT_C,
    board_warn_c: float = BOARD_WARN_C,
    board_hot_c: float = BOARD_HOT_C,
) -> dict[str, Any]:
    """Add temperature summary, alert list and an overall status."""

    health = dict(health or {})
    boards: list[dict[str, Any]] = list(health.get("boards") or [])
    fans: list[dict[str, Any]] = list(health.get("fans") or [])
    alerts: list[dict[str, Any]] = []

    temperatures: list[float] = []
    for board in boards:
        value, is_chip = _board_temperature(board)
        if value is None:
            continue
        temperatures.append(value)
        label = f"Board {int(board.get('index', 0)) + 1}"
        warning, hot = (warn_c, hot_c) if is_chip else (board_warn_c, board_hot_c)
        if value >= hot:
            alerts.append(
                {
                    "level": "critical",
                    "scope": "temperature",
                    "message": f"{label} is {value:.1f}°C — above the safe limit.",
                }
            )
        elif value >= warning:
            alerts.append(
                {
                    "level": "warn",
                    "scope": "temperature",
                    "message": f"{label} is {value:.1f}°C — running warm.",
                }
            )
        chips = _number(board.get("chips"))
        if chips is not None and chips <= 0:
            alerts.append(
                {
                    "level": "critical",
                    "scope": "board",
                    "message": f"{label} reports no active chips.",
                }
            )

    if temperatures:
        health["max_temp_c"] = round(max(temperatures), 1)
        health["avg_temp_c"] = round(sum(temperatures) / len(temperatures), 1)
    else:
        fallback = _number(health.get("temp_c"))
        if fallback is not None and fallback > 0:
            health["max_temp_c"] = round(fallback, 1)
            health["avg_temp_c"] = round(fallback, 1)
            temperature = fallback
            if temperature >= hot_c:
                alerts.append(
                    {
                        "level": "critical",
                        "scope": "temperature",
                        "message": f"Miner temperature is {temperature:.1f}°C.",
                    }
                )
            elif temperature >= warn_c:
                alerts.append(
                    {
                        "level": "warn",
                        "scope": "temperature",
                        "message": f"Miner temperature is {temperature:.1f}°C — running warm.",
                    }
                )

    for fan in fans:
        rpm = _number(fan.get("rpm"))
        if rpm is not None and rpm <= 0:
            alerts.append(
                {
                    "level": "critical",
                    "scope": "fan",
                    "message": f"Fan {int(fan.get('index', 0)) + 1} is not spinning.",
                }
            )

    board_count = len(boards)
    hashrate = _number(health.get("hashrate_ths"))
    uptime = _number(health.get("uptime_s"))
    if board_count and hashrate is not None and hashrate <= 0:
        if uptime is None or uptime > 300:
            alerts.append(
                {
                    "level": "warn",
                    "scope": "hashrate",
                    "message": "Miner reports 0 TH/s. Check the pool and hash boards.",
                }
            )

    # Missing boards are only alarming once the miner has had time to start.
    if uptime is not None and uptime > 600 and boards:
        missing = [b for b in boards if _number(b.get("chips")) == 0]
        if missing:
            alerts.append(
                {
                    "level": "warn",
                    "scope": "board",
                    "message": f"{len(missing)} hash board(s) report zero chips.",
                }
            )

    health["boards"] = boards
    health["fans"] = fans
    health["alerts"] = alerts
    health["status"] = _overall_status(health, alerts)
    health["updated_at"] = time.time()
    return health


def _overall_status(health: dict[str, Any], alerts: Iterable[dict[str, Any]]) -> str:
    levels = {str(item.get("level")) for item in alerts}
    if "critical" in levels:
        return "critical"
    if "warn" in levels:
        return "warn"
    if health.get("hashrate_ths") is None and not health.get("boards") and not health.get("fans"):
        return "unknown"
    return "ok"


def empty() -> dict[str, Any]:
    return finalize({"hashrate_ths": None, "boards": [], "fans": []})
