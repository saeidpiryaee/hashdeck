"""Small, dependency-light crypto helpers for miner APIs.

Antminer uses HTTP Digest (handled by requests). Whatsminer uses two
different token/AES schemes depending on firmware generation; both are
implemented here so the app does not depend on a vendor SDK.
"""

from __future__ import annotations

import hashlib
import struct

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

_CRYPT_B64 = "./0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"


def _to64(value: int, count: int) -> str:
    out = []
    for _ in range(count):
        out.append(_CRYPT_B64[value & 0x3F])
        value >>= 6
    return "".join(out)


def md5_crypt(password: str, salt: str) -> str:
    """Return the MD5-crypt hash used by Whatsminer API v2 tokens.

    This is the traditional ``$1$`` scheme, not a password hashing choice for
    storage. The miner firmware requires this exact algorithm for its token
    handshake.
    """

    password_b = password.encode("utf-8")
    if not isinstance(salt, str):
        salt = str(salt)
    if salt.startswith("$1$"):
        salt = salt[3:].split("$", 1)[0]
    salt_b = salt[:8].encode("utf-8")

    ctx = hashlib.md5(password_b + salt_b + password_b).digest()
    final = password_b + b"$1$" + salt_b

    remaining = len(password_b)
    while remaining > 0:
        final += ctx[: min(16, remaining)]
        remaining -= 16

    remaining = len(password_b)
    while remaining:
        if remaining & 1:
            final += b"\x00"
        else:
            final += password_b[:1]
        remaining >>= 1

    ctx = hashlib.md5(final).digest()
    for index in range(1000):
        piece = bytearray()
        if index & 1:
            piece += password_b
        else:
            piece += ctx
        if index % 3:
            piece += salt_b
        if index % 7:
            piece += password_b
        if index & 1:
            piece += ctx
        else:
            piece += password_b
        ctx = hashlib.md5(piece).digest()

    encoded = ""
    groups = ((0, 6, 12), (1, 7, 13), (2, 8, 14), (3, 9, 15), (4, 10, 5))
    for a, b, c in groups:
        encoded += _to64((ctx[a] << 16) | (ctx[b] << 8) | ctx[c], 4)
    encoded += _to64(ctx[11], 2)
    return f"$1${salt_b.decode('utf-8')}${encoded}"


def aes_ecb_encrypt(plaintext: bytes, key: bytes) -> bytes:
    padder = padding.PKCS7(128).padder()
    padded = padder.update(plaintext) + padder.finalize()
    encryptor = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    return encryptor.update(padded) + encryptor.finalize()


def aes_ecb_decrypt(ciphertext: bytes, key: bytes) -> bytes:
    decryptor = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
    padded = decryptor.update(ciphertext) + decryptor.finalize()
    # Whatsminer v2 responses are usually zero padded, while v3 responses
    # use PKCS#7. Try both rather than assuming a firmware generation.
    try:
        unpadder = padding.PKCS7(128).unpadder()
        return unpadder.update(padded) + unpadder.finalize()
    except ValueError:
        return padded.rstrip(b"\x00")


def pack_u32(value: int) -> bytes:
    return struct.pack("<I", value)


def unpack_u32(value: bytes) -> int:
    return struct.unpack("<I", value)[0]
