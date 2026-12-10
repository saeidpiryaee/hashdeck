"""Minimal cgminer-style JSON API client.

Antminer, AvalonMiner and older Innosilicon firmware all expose a very similar
newline-delimited JSON API on TCP port 4028. The reply is sometimes JSON and
sometimes the classic ``STATUS=S,...|POOLS=...`` text format, so this module
also contains a tolerant parser for both.
"""

from __future__ import annotations

import json
import socket
import time
from typing import Any


class CgminerError(RuntimeError):
    pass


def _recv_reply(sock: socket.socket, deadline: float, max_bytes: int = 4 * 1024 * 1024) -> str:
    chunks = bytearray()
    while time.monotonic() < deadline and len(chunks) < max_bytes:
        try:
            chunk = sock.recv(65536)
        except socket.timeout:
            break
        if not chunk:
            break
        chunks.extend(chunk)
        text = chunks.decode("utf-8", errors="replace").strip("\x00 \t\r\n")
        if not text:
            continue
        try:
            json.loads(text)
        except ValueError:
            continue
        return text
    if not chunks:
        raise CgminerError("No response from the miner API.")
    return chunks.decode("utf-8", errors="replace").strip("\x00 \t\r\n")


def exchange_text(
    ip: str,
    payload: str,
    timeout: float = 3.0,
    port: int = 4028,
) -> str:
    """Send a raw text command and return the reply."""

    deadline = time.monotonic() + timeout
    try:
        with socket.create_connection((ip, port), timeout=timeout) as sock:
            sock.settimeout(max(0.2, min(timeout, deadline - time.monotonic())))
            sock.sendall(payload.encode("utf-8") + b"\n")
            try:
                sock.shutdown(socket.SHUT_WR)
            except OSError:
                pass
            return _recv_reply(sock, deadline)
    except (OSError, CgminerError):
        raise
    except Exception as exc:  # pragma: no cover - defensive
        raise CgminerError(str(exc)) from exc


def query(
    ip: str,
    command: str,
    timeout: float = 3.0,
    port: int = 4028,
    parameter: Any = None,
) -> Any:
    """Send a JSON command and decode the reply.

    Falls back to the plain ``command|parameter`` format when firmware does
    not understand JSON requests.
    """

    payload: dict[str, Any] = {"command": command}
    if parameter is not None:
        payload["parameter"] = parameter
    text = exchange_text(
        ip,
        json.dumps(payload, separators=(",", ":")),
        timeout=timeout,
        port=port,
    )
    try:
        return json.loads(text)
    except ValueError:
        pass

    # Some older firmware ignores the JSON wrapper and answers the classic
    # pipe-separated format only. Retry with the plain command if needed.
    plain = command if parameter is None else f"{command}|{parameter}"
    try:
        text = exchange_text(ip, plain, timeout=timeout, port=port)
        return json.loads(text)
    except (CgminerError, ValueError):
        return parse_sections(text)


def parse_sections(text: str) -> list[dict[str, str]]:
    """Parse ``STATUS=S,...|POOLS=...`` style replies into sections."""

    sections: list[dict[str, str]] = []
    for raw in (text or "").split("|"):
        raw = raw.strip("\x00 \t\r\n")
        if not raw:
            continue
        sections.append(parse_section(raw))
    return sections


def parse_section(raw: str) -> dict[str, str]:
    """Parse one comma-separated cgminer section."""

    head, _, rest = raw.partition(",")
    values: dict[str, str] = {}
    if "=" in head:
        key, value = head.split("=", 1)
        values[key.strip()] = value.strip()
        values["_type"] = key.strip()
    else:
        values["_type"] = head.strip()
    for part in rest.split(","):
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def section_of(sections: list[dict[str, str]], name: str) -> dict[str, str] | None:
    wanted = name.upper()
    for section in sections:
        if str(section.get("_type") or "").upper() == wanted:
            return section
    return None


def sections_of(sections: list[dict[str, str]], name: str) -> list[dict[str, str]]:
    wanted = name.upper()
    return [item for item in sections if str(item.get("_type") or "").upper() == wanted]
