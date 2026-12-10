"""Shared validation and naming helpers."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

WORKER_TOKENS = ("{ip}", "{last}", "{octet3}", "{model}", "{index}", "{vendor}")
_POOL_SCHEMES = {"stratum+tcp", "stratum+ssl", "stratum+tls", "stratum"}
_NUMBERED_WORKER_RE = re.compile(r"^(?P<base>.+?)\.(?P<number>\d{1,6})$")
MAX_WORKER_NUMBER = 1_000_000


def normalise_pool_url(value: str) -> str:
    """Validate a stratum URL and add a sensible scheme when omitted."""

    value = (value or "").strip()
    if not value:
        raise ValueError("Enter a pool URL.")
    if any(char.isspace() for char in value):
        raise ValueError("Pool URL cannot contain spaces.")
    if "://" not in value:
        value = "stratum+tcp://" + value
    parts = urlsplit(value)
    if parts.scheme.lower() not in _POOL_SCHEMES:
        raise ValueError("Pool URL must use stratum+tcp://, stratum+ssl://, or host:port.")
    if not parts.hostname:
        raise ValueError("Pool URL is missing a hostname.")
    try:
        port = parts.port
    except ValueError as exc:
        raise ValueError("Pool URL has an invalid port.") from exc
    if port is None:
        raise ValueError("Pool URL must include a port, for example pool.example.com:3333.")
    if not (1 <= port <= 65535):
        raise ValueError("Pool port must be between 1 and 65535.")
    return urlunsplit(parts)


def validate_worker(template: str) -> str:
    template = (template or "").strip()
    if not template:
        raise ValueError("Enter a worker name or template.")
    if len(template) > 160:
        raise ValueError("Worker name is too long (160 characters max).")
    if any(char.isspace() for char in template):
        raise ValueError("Worker name cannot contain spaces.")
    if "/" in template:
        raise ValueError("Worker name cannot contain '/'.")
    unknown = set(re.findall(r"\{[^}]*\}", template)) - set(WORKER_TOKENS)
    if unknown:
        raise ValueError(f"Unknown worker token: {', '.join(sorted(unknown))}.")
    return template


def _slug_model(model: str) -> str:
    model = (model or "").strip().lower()
    model = re.sub(r"^(antminer|whatsminer|avalonminer|avalon|innosilicon)\s+", "", model)
    model = re.sub(r"[^a-z0-9]+", "-", model).strip("-")
    return model or "miner"


def render_worker(template: str, record: dict[str, Any], index: int = 1) -> str:
    ip = str(record.get("ip") or "")
    octets = ip.split(".")
    mapping = {
        "{ip}": ip,
        "{last}": octets[-1] if len(octets) == 4 else ip,
        "{octet3}": octets[-2] if len(octets) == 4 else ip,
        "{model}": _slug_model(str(record.get("model") or "")),
        "{index}": str(index),
        "{vendor}": str(record.get("vendor") or "miner"),
    }
    worker = template
    for token, value in mapping.items():
        worker = worker.replace(token, value)
    return worker


def worker_is_template(value: str) -> bool:
    return any(token in (value or "") for token in WORKER_TOKENS)


def parse_worker_spec(value: str, start: int = 1) -> tuple[str, int, bool]:
    """Split a worker name into a base, the first number and a template flag.

    ``saeed`` with start 1 becomes the base ``saeed`` at 1, while
    ``saeed.011`` pulls the starting number from the name itself.
    Values containing tokens such as ``{last}`` are left as templates.
    """

    value = validate_worker(value)
    try:
        effective_start = int(start)
    except (TypeError, ValueError) as exc:
        raise ValueError("Start number must be a whole number.") from exc
    if effective_start < 0 or effective_start > MAX_WORKER_NUMBER:
        raise ValueError(f"Start number must be between 0 and {MAX_WORKER_NUMBER}.")
    if worker_is_template(value):
        return value, effective_start, True
    match = _NUMBERED_WORKER_RE.match(value)
    if match:
        return match.group("base"), int(match.group("number")), False
    return value, effective_start, False


def format_numbered_worker(base: str, number: int) -> str:
    return f"{base}.{number:03d}"


def plan_worker_names(
    template: str,
    records: list[dict[str, Any]],
    start: int = 1,
) -> dict[str, str]:
    """Assign a unique worker name to every record.

    Plain base names are numbered in list order (``saeed.001``,
    ``saeed.002`` …). Templates are rendered per miner and must not collide.
    """

    spec, effective_start, is_template = parse_worker_spec(template, start)
    names: dict[str, str] = {}
    owners: dict[str, str] = {}
    for offset, record in enumerate(records):
        ip = str(record.get("ip") or "")
        if is_template:
            name = render_worker(spec, record, index=effective_start + offset)
        else:
            name = format_numbered_worker(spec, effective_start + offset)
        if len(name) > 160:
            raise ValueError(
                f"Worker name '{name}' is too long (160 characters max) once numbering is added."
            )
        if name in owners and owners[name] != ip:
            raise ValueError(
                f"Worker name '{name}' would be used by both {owners[name]} and {ip}. "
                "Use a base name (auto-numbered) or a unique token such as {last}."
            )
        owners[name] = ip
        names[ip] = name
    return names


def validate_pool_password(value: str) -> str:
    value = value if value is not None else ""
    if "\n" in value or "\r" in value:
        raise ValueError("Pool password cannot contain line breaks.")
    if len(value) > 128:
        raise ValueError("Pool password is too long.")
    return value


def public_miner(record: dict[str, Any]) -> dict[str, Any]:
    """Strip credentials before sending miner data to the browser."""

    result = {key: value for key, value in record.items() if key != "auth"}
    if "pools" in result and isinstance(result["pools"], list):
        result["pools"] = [
            {key: value for key, value in pool.items() if key != "password"}
            for pool in result["pools"]
        ]
    return result
