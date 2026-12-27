"""Encrypt the stored Outlook session, and SharePoint's (sharepoint_session.py), at rest.

The session (the bearer token, the sign-in browser's Microsoft cookies and the
account) is sealed with
AES-256-GCM under a key derived by scrypt from ``OUTLOOK_SECRET`` and a random
salt kept beside the file. The secret lives only in the environment
(compose/outlook.yml, from lolloctl), never on the data volume, so reading the
volume alone — a stray copy, a mounted backup — does not reveal the token.

Unlike the vault, there is no passphrase and no lock: the sidecar must renew
the token unattended, so the key is available whenever the process runs. This is
encryption at rest, not an approval gate, and someone holding both the volume and
the stack's environment can open it (docs/outlook.md says so).
"""

from __future__ import annotations

import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_BYTES = 32
NONCE_BYTES = 12
SALT_BYTES = 16
# v2: the REST session. A file sealed by the Graph version (v1) fails to open and
# counts as no connection.
_AAD = b"lollo-outlook-session-v2"

# 2^15 * 8 * 128 bytes = 32 MiB per derivation; done once at startup, not per call.
_N, _R, _P = 2**15, 8, 1


class CryptoError(Exception):
    """Wrong key, or the data was changed."""


def load_or_create_salt(path: str) -> bytes:
    try:
        with open(path, "rb") as handle:
            salt = handle.read()
        if len(salt) == SALT_BYTES:
            return salt
    except FileNotFoundError:
        pass
    salt = os.urandom(SALT_BYTES)
    tmp = f"{path}.tmp"
    with open(tmp, "wb") as handle:
        handle.write(salt)
    os.replace(tmp, path)
    return salt


def derive_key(secret: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        secret.encode("utf-8"),
        salt=salt,
        n=_N,
        r=_R,
        p=_P,
        maxmem=64 * 1024 * 1024,
        dklen=KEY_BYTES,
    )


def seal(key: bytes, plaintext: bytes, kind: bytes | None = None) -> bytes:
    """`kind` names what is sealed: one kind of file never opens as another."""
    nonce = os.urandom(NONCE_BYTES)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, kind or _AAD)


def open_sealed(key: bytes, blob: bytes, kind: bytes | None = None) -> bytes:
    if len(blob) < NONCE_BYTES + 16:
        raise CryptoError("ciphertext too short")
    try:
        return AESGCM(key).decrypt(blob[:NONCE_BYTES], blob[NONCE_BYTES:], kind or _AAD)
    except InvalidTag as error:
        raise CryptoError("wrong key or tampered data") from error
