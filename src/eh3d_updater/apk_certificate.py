# =============================================================================
# EH3D-UPDATER - The certificate an Android app is signed with: apk_certificate.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Which certificate an APK of the suite is signed with, and whether it is the one of its releases.

Only the certificates that the APK Signing Block declares are read (signature schemes v2, v3 and v3.1; a v1-only APK has none and is refused). The signature itself is
not verified here: the phone does that when the app is installed, so an APK that merely names the right certificate does not install there.

Settings (`~/.eh3d_updater_settings.json`), each with an environment variable that wins over it:

* `require_apk_certificate` (`EH3D_UPDATER_REQUIRE_APK_CERTIFICATE`): on; only a clear no (0, false, no, off) turns it off.
* `apk_certificate_sha256` (`EH3D_UPDATER_APK_CERTIFICATE_SHA256`): another SHA-256 fingerprint, for the day the key changes or for a build of your own.

Standard library only."""
from __future__ import annotations

import hashlib
import os
import struct
from collections.abc import Iterator
from pathlib import Path

from .settings import load_settings

#: SHA-256 of the certificate the published Android releases of EH3D are signed with (a public fingerprint, not a key).
RELEASE_CERTIFICATE_SHA256 = "ae989e9f93c6f5e62d5e9e27685fa926a1bfaf41d50c4205478ba53754e63b01"
_OFF = ("0", "false", "no", "off")
_MAGIC = b"APK Sig Block 42"
_END_OF_DIRECTORY = b"PK\x05\x06"
_SCHEMES = (0x7109871A, 0xF05368C0, 0x1B93AD61)  # v2, v3, v3.1
_MAX_BLOCK = 16 * 1024 * 1024


def required() -> bool:
    value = os.environ.get("EH3D_UPDATER_REQUIRE_APK_CERTIFICATE")
    if not value:
        value = load_settings().get("require_apk_certificate")
    return value is None or str(value).strip().lower() not in _OFF


def expected_fingerprint() -> str:
    """The fingerprint asked for, in lower case without separators. A value that is not a fingerprint matches nothing, so it refuses."""
    value = os.environ.get("EH3D_UPDATER_APK_CERTIFICATE_SHA256") or load_settings().get("apk_certificate_sha256")
    if value is None or value == "":
        return RELEASE_CERTIFICATE_SHA256
    return str(value).replace(":", "").replace(" ", "").strip().lower()


def _items(data: bytes) -> Iterator[bytes]:
    """The parts of a sequence of length-prefixed values. Raises ValueError when a length leaves the data."""
    offset = 0
    while offset < len(data):
        if offset + 4 > len(data):
            raise ValueError("cut length")
        length = struct.unpack_from("<I", data, offset)[0]
        end = offset + 4 + length
        if end > len(data):
            raise ValueError("cut value")
        yield data[offset + 4:end]
        offset = end


def _signing_block(apk: Path) -> bytes:
    """The entries of the APK Signing Block, or b"" when the file has none. Raises ValueError for a damaged file."""
    size = apk.stat().st_size
    with open(apk, "rb") as handle:
        handle.seek(max(0, size - 65557))  # the end record and the longest comment
        tail = handle.read()
        at = tail.rfind(_END_OF_DIRECTORY)
        while at >= 0 and not (at + 22 <= len(tail) and at + 22 + struct.unpack_from("<H", tail, at + 20)[0] == len(tail)):
            at = tail.rfind(_END_OF_DIRECTORY, 0, at)
        if at < 0:
            raise ValueError("not a zip file")
        directory = struct.unpack_from("<I", tail, at + 16)[0]
        if directory < 32 or directory > size:
            return b""
        handle.seek(directory - 24)
        footer = handle.read(24)
        if footer[8:] != _MAGIC:
            return b""
        length = struct.unpack_from("<Q", footer)[0]
        if not 24 <= length <= min(_MAX_BLOCK, directory - 8):
            raise ValueError("bad signing block size")
        handle.seek(directory - length - 8)
        block = handle.read(length + 8)
    if struct.unpack_from("<Q", block)[0] != length:
        raise ValueError("the two sizes of the signing block differ")
    return block[8:-24]


def fingerprints(apk: Path) -> list[str]:
    """The SHA-256 of the certificate of every signer of the APK. Empty when there is none that can be read."""
    try:
        pairs = _signing_block(apk)
        found: list[str] = []
        offset = 0
        while offset < len(pairs):
            length = struct.unpack_from("<Q", pairs, offset)[0]
            if not 4 <= length <= len(pairs) - offset - 8:
                raise ValueError("bad entry")
            scheme = struct.unpack_from("<I", pairs, offset + 8)[0]
            value = pairs[offset + 12:offset + 8 + length]
            offset += 8 + length
            if scheme not in _SCHEMES:
                continue
            for signer in _items(next(_items(value))):
                signed = next(_items(signer))
                parts = _items(signed)
                next(parts)  # the digests
                certificate = next(_items(next(parts)))
                found.append(hashlib.sha256(certificate).hexdigest())
        return found
    except (OSError, ValueError, struct.error, StopIteration):
        return []


def problem(apk: Path) -> str | None:
    """None when the APK may be installed; else the fingerprint that was found (or "none")."""
    if not required():
        return None
    wanted = expected_fingerprint()
    found = fingerprints(apk)
    if found and all(item == wanted for item in found):
        return None
    return next((item for item in found if item != wanted), "none")
