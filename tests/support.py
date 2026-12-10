"""Small local mock miners used by the test suite.

The mocks speak the real wire protocols closely enough to exercise token
generation, AES encryption, digest authentication and config preservation.
They never listen on the public interface.
"""

from __future__ import annotations

import base64
import hashlib
import json
import socket
import socketserver
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from minerlib.crypto import aes_ecb_decrypt, aes_ecb_encrypt, md5_crypt


def _b64_encrypt(payload: dict[str, Any], key: bytes) -> str:
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.b64encode(aes_ecb_encrypt(raw, key)).decode("ascii")


# ---------------------------------------------------------------------------
# Antminer HTTP Digest mock
# ---------------------------------------------------------------------------


class _AntminerHandler(BaseHTTPRequestHandler):
    server_version = "AntminerMock/1.0"
    protocol_version = "HTTP/1.1"

    @property
    def mock(self) -> "MockAntminer":
        return self.server.mock  # type: ignore[attr-defined]

    def log_message(self, *args: Any) -> None:  # noqa: A003 - quiet tests
        return

    def _send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, text: str, content_type: str = "text/html", status: int = 200) -> None:
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _challenge(self) -> None:
        # Close the connection so a POST body that was not read cannot be
        # mistaken for the next pipelined request.
        self.close_connection = True
        self.send_response(401)
        self.send_header(
            "WWW-Authenticate",
            f'Digest realm="{self.mock.realm}", nonce="{self.mock.nonce}", qop="auth", algorithm=MD5',
        )
        self.send_header("Connection", "close")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _authorised(self) -> bool:
        header = self.headers.get("Authorization", "")
        if not header.startswith("Digest "):
            return False
        values: dict[str, str] = {}
        for part in header[7:].split(","):
            if "=" not in part:
                continue
            key, value = part.strip().split("=", 1)
            values[key] = value.strip().strip('"')
        if values.get("username") != self.mock.username:
            return False
        ha1 = hashlib.md5(
            f"{self.mock.username}:{self.mock.realm}:{self.mock.password}".encode()
        ).hexdigest()
        ha2 = hashlib.md5(f"{self.command}:{values.get('uri', self.path)}".encode()).hexdigest()
        if values.get("qop") == "auth":
            expected = hashlib.md5(
                f"{ha1}:{values.get('nonce')}:{values.get('nc')}:{values.get('cnonce')}:auth:{ha2}".encode()
            ).hexdigest()
        else:
            expected = hashlib.md5(f"{ha1}:{values.get('nonce')}:{ha2}".encode()).hexdigest()
        return expected == values.get("response")

    def _require_auth(self) -> bool:
        if self.mock.require_auth and not self._authorised():
            self._challenge()
            return False
        return True

    def do_GET(self) -> None:  # noqa: N802 - http.server API
        if self.path == "/":
            self._send_text(
                f"<html><head><title>{self.mock.public_title}</title></head><body>login</body></html>"
            )
            return
        if not self._require_auth():
            return
        if self.path == "/cgi-bin/miner_type.cgi":
            self._send_json(
                {
                    "miner_type": "Antminer S19K Pro",
                    "subtype": "AMLCtrl_A3HB70",
                    "fw_version": "Fri Apr 18 16:15:41 CST 2025",
                }
            )
        elif self.path == "/cgi-bin/get_system_info.cgi":
            self._send_json(
                {
                    "hostname": "ant-one",
                    "macaddr": "AA:BB:CC:DD:EE:01",
                    "system_filesystem_version": "FD-1.5",
                }
            )
        elif self.path == "/cgi-bin/get_miner_conf.cgi":
            self._send_json(self.mock.config)
        else:
            self._send_json({"stats": "error", "msg": "not found"}, status=404)

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        if not self._require_auth():
            return
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length)
        if self.path != "/cgi-bin/set_miner_conf.cgi":
            self._send_json({"stats": "error", "msg": "not found"}, status=404)
            return
        try:
            payload = json.loads(body.decode("utf-8"))
        except ValueError:
            self._send_json({"stats": "error", "code": "M001", "msg": "Illegal request!"})
            return
        self.mock.set_payloads.append(payload)
        if self.mock.reject_write:
            self._send_json({"stats": "error", "code": "M001", "msg": "Illegal request!"})
            return
        pools = payload.get("pools")
        if isinstance(pools, list):
            self.mock.config["pools"] = pools
        self._send_json({"stats": "success", "code": "M000", "msg": "OK!"})


class MockAntminer:
    def __init__(
        self,
        username: str = "root",
        password: str = "root",
        public_title: str = "AntMiner S19K Pro",
    ) -> None:
        self.username = username
        self.password = password
        self.public_title = public_title
        self.realm = "antminer"
        self.nonce = "0123456789abcdef"
        self.require_auth = True
        self.reject_write = False
        self.set_payloads: list[dict[str, Any]] = []
        self.config: dict[str, Any] = {
            "pools": [
                {"url": "stratum+tcp://old.example.com:3333", "user": "old.rig", "pass": "oldpass"},
                {"url": "stratum+tcp://backup.example.com:3333", "user": "backup.rig", "pass": "backuppass"},
                {"url": "", "user": "", "pass": ""},
            ],
            "bitmain-user-ip-cat": False,
            "bitmain-fan-ctrl": True,
            "bitmain-fan-pwm": 80,
            "bitmain-work-mode": 0,
            "bitmain-hashrate-percent": "100",
        }
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _AntminerHandler)
        self.httpd.mock = self  # type: ignore[attr-defined]
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self) -> "MockAntminer":
        self.thread.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


# ---------------------------------------------------------------------------
# Antminer cgminer API mock (TCP 4028)
# ---------------------------------------------------------------------------


class _CgminerHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        chunks = bytearray()
        request = None
        while True:
            chunk = self.request.recv(65536)
            if not chunk:
                break
            chunks.extend(chunk)
            text = chunks.decode("utf-8", errors="replace").strip("\x00 \t\r\n")
            try:
                request = json.loads(text)
            except ValueError:
                continue
            break
        if not isinstance(request, dict):
            return
        response = self.server.responses.get(str(request.get("command") or ""))  # type: ignore[attr-defined]
        if response is not None:
            self.request.sendall(json.dumps(response, separators=(",", ":")).encode("utf-8") + b"\x00")


class MockAntminerCgminer:
    def __init__(self, model: str = "Antminer S19k Pro") -> None:
        is_antminer = "antminer" in model.lower()
        first_stat: dict[str, object] = {"Miner": "uart_trans.1.3", "Type": model}
        if is_antminer:
            first_stat["BMMiner"] = "1.0.0"
        self.responses = {
            "stats": {
                "STATUS": [{"STATUS": "S", "Code": 70, "Msg": "CGMiner stats"}],
                "STATS": [
                    first_stat,
                    {"STATS": 0, "ID": "BTM_SOC0", "Name": "BTM_SOC" if is_antminer else "OTHER"},
                ],
            },
            "pools": {
                "STATUS": [{"STATUS": "S", "Code": 7, "Msg": "3 Pool(s)"}],
                "POOLS": [
                    {"POOL": 0, "URL": "stratum+tcp://old.example.com:3333", "User": "old.worker", "Status": "Alive"},
                    {"POOL": 1, "URL": "stratum+tcp://old.example.com:3333", "User": "old.worker", "Status": "Alive"},
                    {"POOL": 2, "URL": "stratum+tcp://old.example.com:3333", "User": "old.worker", "Status": "Alive"},
                ],
            },
        }
        self.server = _ThreadedTCPServer(("127.0.0.1", 0), _CgminerHandler)
        self.server.responses = self.responses  # type: ignore[attr-defined]
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> "MockAntminerCgminer":
        self.thread.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


# ---------------------------------------------------------------------------
# Whatsminer TCP mocks
# ---------------------------------------------------------------------------


class _ThreadedTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


class _V2Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        chunks = bytearray()
        while True:
            chunk = self.request.recv(65536)
            if not chunk:
                break
            chunks.extend(chunk)
        if not chunks:
            return
        try:
            request = json.loads(chunks.decode("utf-8"))
        except ValueError:
            return
        response = self.server.mock.handle_v2(request)  # type: ignore[attr-defined]
        if response is not None:
            self.request.sendall(json.dumps(response, separators=(",", ":")).encode("utf-8"))


class MockWhatsminerV2:
    def __init__(
        self,
        password: str = "admin",
        deny_write: bool = False,
        apply_write: bool = True,
    ) -> None:
        self.password = password
        self.deny_write = deny_write
        self.apply_write = apply_write
        self.salt = "salt1234"
        self.newsalt = "newsalt1"
        self.time = str(int(time.time()))
        self.write_params: dict[str, Any] | None = None
        self.token_requests = 0
        self.pools = [
            {
                "POOL": 0,
                "URL": "stratum+tcp://old.example.com:3333",
                "User": "old.worker",
                "Status": "Alive",
            },
            {
                "POOL": 1,
                "URL": "stratum+tcp://backup.example.com:3333",
                "User": "backup.worker",
                "Status": "Dead",
            },
        ]
        self.server = _ThreadedTCPServer(("127.0.0.1", 0), _V2Handler)
        self.server.mock = self  # type: ignore[attr-defined]
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> "MockWhatsminerV2":
        self.thread.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def _token(self) -> tuple[str, str]:
        hashed = md5_crypt(self.password, "$1$" + self.salt + "$")
        key = hashed.rsplit("$", 1)[-1]
        sign = md5_crypt(key + self.time, "$1$" + self.newsalt + "$").rsplit("$", 1)[-1]
        return key, sign

    def handle_v2(self, request: dict[str, Any]) -> dict[str, Any] | None:
        if request.get("cmd") == "get_token":
            self.token_requests += 1
            self.time = str(int(time.time()))
            return {
                "STATUS": [{"STATUS": "S", "Msg": "get_token"}],
                "Code": 131,
                "Msg": {"time": self.time, "salt": self.salt, "newsalt": self.newsalt},
            }
        if request.get("cmd") == "summary":
            return {
                "Code": 131,
                "Msg": {
                    "MHS av": 102_000_000.0,
                    "MHS 1m": 103_000_000.0,
                    "Chip Temp Avg": 64.5,
                    "Power Mode": "normal",
                },
            }
        if request.get("cmd") == "pools":
            return {"Code": 131, "Msg": self.pools}
        if request.get("cmd") == "get_miner_info":
            return {
                "Code": 131,
                "Msg": {
                    "miner_type": "M50 VK30",
                    "hostname": "wm-one",
                    "mac": "AA:BB:CC:DD:EE:02",
                },
            }
        if request.get("cmd") == "get_version":
            return {"Code": 131, "Msg": {"fw_ver": "2025.01", "platform": "M50"}}
        if request.get("enc") == 1:
            key = hashlib.sha256(self._token()[0].encode()).digest()
            if self.deny_write:
                reply = {
                    "STATUS": "E",
                    "When": int(time.time()),
                    "Code": 45,
                    "Msg": "can't access write cmd",
                    "Description": "",
                }
                return {"enc": _b64_encrypt(reply, key)}
            try:
                plaintext = aes_ecb_decrypt(base64.b64decode(str(request.get("data") or "")), key)
                command = json.loads(plaintext.decode("utf-8").rstrip("\x00"))
            except Exception:
                return {"Code": 23, "Msg": "bad encrypted request"}
            if command.get("cmd") != "update_pools" or command.get("token") != self._token()[1]:
                reply = {"STATUS": "E", "Code": 45, "Msg": "can't access write cmd"}
                return {"enc": _b64_encrypt(reply, key)}
            self.write_params = {name: value for name, value in command.items() if name != "token"}
            if self.apply_write:
                self.pools = [
                    {
                        "POOL": slot,
                        "URL": command.get(f"pool{slot}"),
                        "User": command.get(f"worker{slot}"),
                        "Status": "Alive",
                    }
                    for slot in (1, 2, 3)
                ]
            reply = {"STATUS": [{"STATUS": "S", "Msg": "update_pools"}], "Code": 131, "Msg": "OK"}
            return {"enc": _b64_encrypt(reply, key)}
        return {"Code": 14, "Msg": "invalid command"}


class _V3Handler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        header = self.request.recv(4)
        if len(header) != 4:
            return
        length = int.from_bytes(header, "little")
        if not 0 < length <= 4 * 1024 * 1024:
            return
        body = bytearray()
        while len(body) < length:
            chunk = self.request.recv(length - len(body))
            if not chunk:
                break
            body.extend(chunk)
        try:
            request = json.loads(body.decode("utf-8"))
        except ValueError:
            return
        response = self.server.mock.handle_v3(request)  # type: ignore[attr-defined]
        raw = json.dumps(response, separators=(",", ":")).encode("utf-8")
        self.request.sendall(len(raw).to_bytes(4, "little") + raw)


class MockWhatsminerV3:
    def __init__(
        self,
        password: str = "admin",
        account: str = "admin",
        deny_write: bool = False,
        apply_write: bool = True,
    ) -> None:
        self.password = password
        self.account = account
        self.deny_write = deny_write
        self.apply_write = apply_write
        self.salt = "v3salt9876543210"
        self.write_params: Any = None
        self.pools: list[dict[str, Any]] = [
            {
                "id": 0,
                "url": "stratum+tcp://old.example.com:3333",
                "account": "old.worker",
                "status": "Alive",
                "stratum-active": True,
            }
        ]
        self.server = _ThreadedTCPServer(("127.0.0.1", 0), _V3Handler)
        self.server.mock = self  # type: ignore[attr-defined]
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> "MockWhatsminerV3":
        self.thread.start()
        return self

    def __exit__(self, *args: Any) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def handle_v3(self, request: dict[str, Any]) -> dict[str, Any]:
        command = request.get("cmd")
        param = request.get("param")
        if command == "get.device.info" and param == "salt":
            return {"code": 0, "when": 1, "msg": {"salt": self.salt}, "desc": ""}
        if command == "get.device.info":
            return {
                "code": 0,
                "msg": {
                    "miner": {"type": "M50 VK30", "miner-sn": "SN123"},
                    "network": {"hostname": "wm-v3", "mac": "AA:BB:CC:DD:EE:03", "ip": "127.0.0.1"},
                    "system": {"fwversion": "3.0.3"},
                },
            }
        if command == "get.miner.status" and param == "pools":
            return {
                "code": 0,
                "msg": {
                    "pools": self.pools
                },
            }
        if command == "get.miner.status" and param == "summary":
            return {
                "code": 0,
                "msg": {
                    "summary": {
                        "hash-average": 102.5,
                        "chip-temp-avg": 61.2,
                    }
                },
            }
        if command == "set.miner.pools":
            if self.deny_write:
                return {"code": -4, "when": 1, "msg": "", "desc": "no permission"}
            timestamp = int(request.get("ts") or 0)
            expected = hashlib.sha256(
                f"set.miner.pools{self.password}{self.salt}{timestamp}".encode()
            ).digest()
            token = base64.b64encode(expected).decode("ascii")[:8]
            if request.get("token") != token or request.get("account") not in {self.account, "super"}:
                return {"code": -4, "when": 1, "msg": "", "desc": "bad token"}
            try:
                plaintext = aes_ecb_decrypt(base64.b64decode(str(param or "")), expected)
                self.write_params = json.loads(plaintext.decode("utf-8"))
            except Exception:
                return {"code": -1, "when": 1, "msg": "bad encrypted param", "desc": ""}
            if self.apply_write:
                self.pools = [
                    {
                        "id": index + 1,
                        "url": item.get("pool"),
                        "account": item.get("worker"),
                        "status": "Alive",
                        "stratum-active": index == 0,
                    }
                    for index, item in enumerate(self.write_params[:3])
                ]
            return {"code": 0, "when": 1, "msg": "OK", "desc": ""}
        return {"code": -2, "when": 1, "msg": "invalid command", "desc": ""}
