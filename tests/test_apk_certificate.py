# =============================================================================
# EH3D-UPDATER - tests/test_apk_certificate.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The certificate of an Android app of a release, with apps made here: a zip with an APK Signing Block, whose signatures are not real."""
from __future__ import annotations

import hashlib
import io
import struct
import zipfile

import pytest

from eh3d_updater import apk_certificate, packages, settings
from test_packages import NAME, _release, key, world  # noqa: F401 - the fixtures of the folder of releases

OURS = b"certificate of the releases"
OTHER = b"certificate of someone else"
V2, V3, V31 = 0x7109871A, 0xF05368C0, 0x1B93AD61


def _prefixed(data: bytes) -> bytes:
    return struct.pack("<I", len(data)) + data


def _signer(certificate: bytes) -> bytes:
    signed = _prefixed(b"") + _prefixed(_prefixed(certificate)) + _prefixed(b"")
    return _prefixed(signed) + _prefixed(b"") + _prefixed(b"")


def _apk(*blocks: tuple[int, list[bytes]]) -> bytes:
    """A zip with a signing block holding, for each (scheme, certificates), one signer for each certificate."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr("AndroidManifest.xml", b"manifest")
    data = buffer.getvalue()
    if not blocks:
        return data
    pairs = b""
    for scheme, certificates in blocks:
        value = _prefixed(b"".join(_prefixed(_signer(item)) for item in certificates))
        pairs += struct.pack("<QI", len(value) + 4, scheme) + value
    size = struct.pack("<Q", len(pairs) + 24)
    block = size + pairs + size + b"APK Sig Block 42"
    at = data.rfind(b"PK\x05\x06")
    directory = struct.unpack_from("<I", data, at + 16)[0]
    end = data[at:at + 16] + struct.pack("<I", directory + len(block)) + data[at + 20:]
    return data[:directory] + block + data[directory:at] + end


@pytest.fixture(autouse=True)
def the_test_certificate(monkeypatch):
    monkeypatch.delenv("EH3D_UPDATER_REQUIRE_APK_CERTIFICATE", raising=False)
    monkeypatch.setenv("EH3D_UPDATER_APK_CERTIFICATE_SHA256", hashlib.sha256(OURS).hexdigest())


def _file(tmp_path, content: bytes):
    path = tmp_path / "app.apk"
    path.write_bytes(content)
    return path


def test_the_made_apk_is_still_a_zip():
    with zipfile.ZipFile(io.BytesIO(_apk((V2, [OURS])))) as bundle:
        assert bundle.read("AndroidManifest.xml") == b"manifest"


@pytest.mark.parametrize("blocks", [((V2, [OURS]),), ((V3, [OURS]),), ((V2, [OURS]), (V3, [OURS]), (V31, [OURS]))])
def test_an_app_with_the_certificate_of_the_releases_passes(tmp_path, blocks):
    assert apk_certificate.problem(_file(tmp_path, _apk(*blocks))) is None


@pytest.mark.parametrize("blocks", [((V2, [OTHER]),), ((V2, [OURS]), (V3, [OTHER])), ((V2, [OURS, OTHER]),), ((V31, [OTHER]), (V2, [OURS]))])
def test_another_certificate_in_any_block_is_refused_and_named(tmp_path, blocks):
    assert apk_certificate.problem(_file(tmp_path, _apk(*blocks))) == hashlib.sha256(OTHER).hexdigest()


@pytest.mark.parametrize("content", [_apk(), b"not a zip", b"", _apk((V2, [OURS]))[:-30], _apk((0x42726577, [OURS]))])
def test_an_app_whose_certificate_cannot_be_read_is_refused(tmp_path, content):
    assert apk_certificate.problem(_file(tmp_path, content)) == "none"


def test_a_damaged_length_inside_the_block_is_refused(tmp_path):
    content = bytearray(_apk((V2, [OURS])))
    start = content.index(struct.pack("<I", V2))
    content[start + 4:start + 8] = struct.pack("<I", 0xFFFFFFF0)
    assert apk_certificate.problem(_file(tmp_path, bytes(content))) == "none"


@pytest.mark.parametrize("value, asked", [("0", False), ("false", False), ("No", False), ("off", False), ("1", True), ("yes", True), ("maybe", True)])
def test_only_a_clear_no_switches_the_requirement_off(tmp_path, monkeypatch, value, asked):
    monkeypatch.setenv("EH3D_UPDATER_REQUIRE_APK_CERTIFICATE", value)
    assert apk_certificate.required() is asked
    assert (apk_certificate.problem(_file(tmp_path, _apk((V2, [OTHER])))) is not None) is asked


def test_the_setting_switches_it_off_and_on(monkeypatch):
    settings.save_settings(require_apk_certificate=False)
    assert apk_certificate.required() is False
    settings.save_settings(require_apk_certificate=True)
    assert apk_certificate.required() is True


def test_the_certificate_asked_for_is_the_published_one_unless_another_is_named(monkeypatch):
    monkeypatch.delenv("EH3D_UPDATER_APK_CERTIFICATE_SHA256")
    settings.save_settings(apk_certificate_sha256="")
    assert apk_certificate.expected_fingerprint() == apk_certificate.RELEASE_CERTIFICATE_SHA256
    assert len(apk_certificate.RELEASE_CERTIFICATE_SHA256) == 64
    settings.save_settings(apk_certificate_sha256="AB:" * 31 + "AB")
    assert apk_certificate.expected_fingerprint() == "ab" * 32


def test_a_value_that_is_not_a_fingerprint_refuses(tmp_path, monkeypatch):
    monkeypatch.setenv("EH3D_UPDATER_APK_CERTIFICATE_SHA256", "mine")
    assert apk_certificate.problem(_file(tmp_path, _apk((V2, [OURS])))) is not None


def test_only_the_certificate_of_the_releases_is_installed(world):
    root, target, private = world
    _release(root, private, "0.1.0", files=[("app-release.apk", "any", _apk((V2, [OURS])))])
    assert packages.install(NAME).ok
    _release(root, private, "0.2.0", files=[("app-release.apk", "any", _apk((V2, [OTHER])))])
    result = packages.install(NAME)
    assert not result.ok and result.message.code == "pkg_apk_certificate", result.message
    assert packages.installed(target, NAME).version == "0.1.0"
    with pytest.raises(packages.InstallError):
        packages.check_release(packages.find_release(root, NAME))
