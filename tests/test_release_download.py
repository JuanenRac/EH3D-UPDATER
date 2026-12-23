# =============================================================================
# EH3D-UPDATER - tests/test_release_download.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The source `releases`: the same signed releases as the folder, served by a stand-in for the addresses of GitHub. Nothing is asked of the network."""
from __future__ import annotations

import io
import json
import shutil
import urllib.error
from pathlib import Path

import pytest
from test_packages import ARCH, NAME, _release, key, world  # noqa: F401 - the fixtures of the signed releases

from eh3d_updater import main, packages, release_download

pytestmark = pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="ssh-keygen is not installed")

PREFIX = f"https://github.com/JuanenRac/{NAME}/releases/"


class _Reply(io.BytesIO):
    def __init__(self, data: bytes, address: str, length: int | None = None) -> None:
        super().__init__(data)
        self._address = address
        self.headers = {"Content-Length": str(len(data) if length is None else length)}

    def geturl(self) -> str:
        return self._address


class _Hub:
    """The releases of one repository: `published` maps a version to its folder, the latest one is the last added."""

    def __init__(self) -> None:
        self.published: dict[str, Path] = {}
        self.asked: list[str] = []
        self.cut: str | None = None

    def open(self, address: str):
        assert release_download.allowed(address)
        self.asked.append(address)
        rest = address.removeprefix(PREFIX)
        if rest == "latest":
            if not self.published:
                raise urllib.error.HTTPError(address, 404, "Not Found", None, None)
            return _Reply(b"", f"{PREFIX}tag/v{list(self.published)[-1]}")
        _download, tag, file = rest.split("/")
        path = self.published.get(tag[1:], Path("nowhere")) / file
        if not path.is_file():
            raise urllib.error.HTTPError(address, 404, "Not Found", None, None)
        data = path.read_bytes()
        if file == self.cut:
            return _Reply(data[: len(data) // 2], address, len(data))
        return _Reply(data, address)


@pytest.fixture
def hub(world, monkeypatch, tmp_path):  # noqa: F811 - the fixture
    monkeypatch.setenv("EH3D_UPDATER_UPDATE_SOURCE", "releases")
    served = _Hub()
    monkeypatch.setattr(release_download, "open_url", served.open)
    _root, target, private = world

    def publish(version: str) -> Path:
        served.published[version] = _release(tmp_path / "published", private, version)
        return served.published[version]

    served.publish = publish
    served.target = target
    return served


def test_the_latest_release_is_downloaded_checked_and_installed(hub):
    hub.publish("1.0.0")
    result = release_download.install(NAME)
    assert result.ok, result.message
    assert packages.installed(hub.target, NAME).version == "1.0.0"
    assert (hub.target / NAME / "1.0.0" / "app" / "program").read_text() == "1.0.0"
    assert not list(hub.target.glob(".download-*"))
    # the record and its signature are asked before any file of the release
    files = [address.rsplit("/", 1)[1] for address in hub.asked if "/download/" in address]
    assert files[:2] == ["eh3d-release.json", "eh3d-release.json.sig"]


def test_only_the_files_of_this_computer_are_downloaded(world, monkeypatch, tmp_path):  # noqa: F811
    _root, _target, private = world
    monkeypatch.setenv("EH3D_UPDATER_UPDATE_SOURCE", "releases")
    served = _Hub()
    monkeypatch.setattr(release_download, "open_url", served.open)
    other = "windows-x86_64"
    served.published["1.0.0"] = _release(tmp_path / "published", private, "1.0.0", files=[
        (f"a-1.0.0-{ARCH}.tar.gz", ARCH, {"app/program": b"mine"}), (f"a-1.0.0-{other}.zip", other, {"app/program": b"other"})])
    assert release_download.install(NAME).ok
    assert not any(other in address for address in served.asked)


@pytest.mark.parametrize("damage, code", [
    ("record", "pkg_bad_signature"),
    ("record_signature_missing", "pkg_no_record"),
    ("record_missing", "pkg_no_record"),
    ("archive", "pkg_file_mismatch"),
    ("archive_missing", "pkg_file_missing"),
    ("archive_signature_missing", "pkg_file_missing"),
    ("cut", "rel_download_failed"),
])
def test_what_has_no_valid_signature_is_not_installed(hub, damage, code):
    hub.publish("1.0.0")
    assert release_download.install(NAME).ok
    folder = hub.publish("1.1.0")
    archive = next(folder.glob("*.tar.gz"))
    if damage == "record":
        (folder / "eh3d-release.json").write_bytes((folder / "eh3d-release.json").read_bytes() + b" ")
    elif damage == "record_signature_missing":
        (folder / "eh3d-release.json.sig").unlink()
    elif damage == "record_missing":
        (folder / "eh3d-release.json").unlink()
    elif damage == "archive":
        data = bytearray(archive.read_bytes())
        data[-1] ^= 1
        archive.write_bytes(bytes(data))
    elif damage == "archive_missing":
        archive.unlink()
    elif damage == "archive_signature_missing":
        Path(f"{archive}.sig").unlink()
    else:
        hub.cut = archive.name
    result = release_download.install(NAME)
    assert not result.ok and result.message.code == code, result.message
    assert packages.installed(hub.target, NAME).version == "1.0.0"
    assert not list(hub.target.glob(".download-*"))


def test_a_signed_record_of_an_earlier_release_published_as_a_newer_one_is_refused(hub):
    hub.publish("1.0.0")
    hub.published["1.1.0"] = hub.published["1.0.0"]
    result = release_download.install(NAME)
    assert not result.ok and result.message.code == "pkg_record_mismatch", result.message
    assert packages.installed(hub.target, NAME) is None


def test_nothing_is_downloaded_when_the_latest_is_installed_or_older(hub):
    hub.publish("2.0.0")
    assert release_download.install(NAME).ok
    hub.asked.clear()
    assert release_download.install(NAME).message.code == "pkg_up_to_date"
    hub.published = {"1.0.0": hub.published["2.0.0"]}
    assert release_download.install(NAME).message.code == "pkg_downgrade"
    assert all(address.endswith("/latest") for address in hub.asked)


def test_a_repository_without_releases_says_so(hub):
    result = release_download.install(NAME)
    assert not result.ok and result.message.code == "rel_no_release"
    assert release_download.install("OTHER-PROJECT").message.code == "rel_not_suite"


def test_the_command_line_installs_checks_and_reports_from_the_releases(hub, capsys, monkeypatch):
    hub.publish("1.0.0")
    parser = main.build_parser()
    args = parser.parse_args(["install", NAME, "--preview"])
    assert args.func(args) == 0 and packages.installed(hub.target, NAME) is None
    args = parser.parse_args(["install", NAME])
    assert args.func(args) == 0
    hub.publish("1.1.0")
    args = parser.parse_args(["check"])
    assert args.func(args) == main.EXIT_UPDATES_AVAILABLE
    capsys.readouterr()
    args = parser.parse_args(["status", "--json"])
    assert args.func(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["source"] == "releases" and report["projects"][0]["release_version"] == "1.1.0"


@pytest.mark.parametrize("address, good", [
    ("https://github.com/JuanenRac/X/releases/latest", True),
    ("https://objects.githubusercontent.com/x", True),
    ("https://release-assets.githubusercontent.com:443/x", True),
    ("http://github.com/x", False),
    ("https://github.com.example.com/x", False),
    ("https://example.com/https://github.com/x", False),
    ("https://user@github.com/x", False),
    ("file:///etc/passwd", False),
])
def test_only_https_addresses_of_github_are_asked(address, good):
    assert release_download.allowed(address) is good
    if not good:
        with pytest.raises(OSError):
            release_download.open_url(address)
        with pytest.raises(OSError):
            release_download._GitHubOnly().redirect_request(None, None, 302, "Found", {}, address)
