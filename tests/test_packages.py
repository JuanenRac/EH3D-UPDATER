# =============================================================================
# EH3D-UPDATER - tests/test_packages.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Installing and updating from a folder of signed releases: real archives, signed with a real SSH key made for the test."""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

from eh3d_updater import evidence, main, packages, settings
from eh3d_updater.install import InstallError

pytestmark = pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="ssh-keygen is not installed")

NAME = "EH3D-PHOENIX-PCB"
ARCH = "linux-x86_64"


@pytest.fixture(scope="session")
def key(tmp_path_factory):
    folder = tmp_path_factory.mktemp("release-key")
    private = folder / "key"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", str(private)], check=True, timeout=60)
    public = (folder / "key.pub").read_text(encoding="utf-8").split()
    signers = folder / "allowed_signers"
    signers.write_text(f"eh3d-release {public[0]} {public[1]}\n", encoding="utf-8")
    return private, signers


@pytest.fixture
def world(tmp_path, monkeypatch, key):
    """A folder of releases, an install folder and the settings that name them."""
    root, target = tmp_path / "releases", tmp_path / "apps"
    root.mkdir()
    monkeypatch.setenv("EH3D_UPDATER_UPDATE_SOURCE", "packages")
    monkeypatch.setenv("EH3D_UPDATER_PACKAGES_ROOT", str(root))
    monkeypatch.setenv("EH3D_UPDATER_PACKAGES_DIR", str(target))
    monkeypatch.setenv("EH3D_UPDATER_PACKAGES_ARCH", ARCH)
    settings.save_settings(release_signers_file=str(key[1]))
    return root, target, key[0]


def _sign(path: Path, private: Path) -> None:
    subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-f", str(private), "-n", "eh3d-release", str(path)], check=True, stdin=subprocess.DEVNULL, capture_output=True, timeout=60)


def _tar(path: Path, files: dict[str, bytes]) -> None:
    with tarfile.open(path, "w:gz") as bundle:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            bundle.addfile(info, io.BytesIO(data))


def _release(root: Path, private: Path, version: str, *, name: str = NAME, in_dist: bool = True, files=None, record_name=None, record_version=None) -> Path:
    """A release folder as the signing script leaves it: packages, their .sig and .sha256, and the signed record."""
    folder = root / name / ("dist" if in_dist else "") / f"release-{version}"
    folder.mkdir(parents=True)
    if files is None:
        files = [(f"{name.lower()}-{version}-{ARCH}.tar.gz", ARCH, {"app/program": version.encode()})]
    entries = []
    for file_name, arch, content in files:
        path = folder / file_name
        if file_name.endswith(".tar.gz"):
            _tar(path, content)
        elif file_name.endswith(".zip"):
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as bundle:
                for member, data in content.items():
                    bundle.writestr(member, data)
        else:
            path.write_bytes(content)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        (folder / f"{file_name}.sha256").write_text(f"{digest}  {file_name}\n", encoding="ascii")
        _sign(path, private)
        entries.append({"name": file_name, "arch": arch, "size": path.stat().st_size, "sha256": digest})
    record = folder / "eh3d-release.json"
    record.write_text(json.dumps({
        "format": "eh3d-release", "format_version": 1,
        "repository": f"JuanenRac/{record_name or name}", "version": record_version or version, "files": entries,
    }), encoding="ascii")
    _sign(record, private)
    return folder


def _program(target: Path, version: str) -> str:
    return (target / NAME / version / "app" / "program").read_text()


def test_the_newest_release_is_installed_from_dist_after_every_check(world):
    root, target, private = world
    _release(root, private, "0.1.0")
    _release(root, private, "0.1.10")
    _release(root, private, "0.1.9")
    result = packages.install(NAME)
    assert result.ok, result.message
    assert packages.installed(target, NAME).version == "0.1.10"
    assert _program(target, "0.1.10") == "0.1.10"
    assert (target / NAME / "0.1.10" / "eh3d-release.json.sig").is_file()
    assert not list((target / NAME).glob(".staging-*"))


def test_a_copy_on_a_share_has_the_releases_directly_under_the_repository(world):
    root, target, private = world
    _release(root, private, "1.0.0", in_dist=False)
    assert packages.install(NAME).ok
    assert _program(target, "1.0.0") == "1.0.0"


def test_folders_that_are_not_a_release_or_not_of_the_suite_are_left_out(world):
    root, _target, private = world
    _release(root, private, "1.0.0")
    (root / NAME / "dist" / "2.0.0-unsigned").mkdir()
    (root / NAME / "dist" / "release-next").mkdir()
    (root / "OTHER-PROJECT" / "dist" / "release-9.0.0").mkdir(parents=True)
    assert {name: [r.version for r in found] for name, found in packages.scan_releases(root).items()} == {NAME: ["1.0.0"]}


def test_an_update_keeps_the_earlier_version_and_it_can_be_restored(world):
    root, target, private = world
    _release(root, private, "1.0.0")
    assert packages.install(NAME).ok
    _release(root, private, "1.1.0")
    assert [(item.name, item.state) for item in packages.overview()] == [(NAME, "outdated")]
    assert packages.install(NAME).ok
    assert packages.installed(target, NAME).previous == ("1.0.0",)
    assert _program(target, "1.0.0") == "1.0.0"
    back = packages.restore(NAME)
    assert back.ok, back.message
    assert packages.installed(target, NAME).version == "1.0.0"
    assert packages.restore(NAME).ok
    assert packages.installed(target, NAME).version == "1.1.0"


def test_nothing_goes_down_unless_a_version_and_the_permission_are_both_given(world):
    root, target, private = world
    newest = _release(root, private, "2.0.0")
    _release(root, private, "1.0.0")
    assert packages.install(NAME).ok
    shutil.rmtree(newest)
    refused = packages.install(NAME)
    assert not refused.ok and refused.message.code == "pkg_downgrade"
    assert packages.install(NAME, version="1.0.0").message.code == "pkg_downgrade"
    # the permission without a number does not make the newest found one acceptable
    assert packages.install(NAME, allow_downgrade=True).message.code == "pkg_downgrade"
    assert packages.installed(target, NAME).version == "2.0.0"
    asked = packages.install(NAME, version="1.0.0", allow_downgrade=True)
    assert asked.ok, asked.message
    assert packages.installed(target, NAME).version == "1.0.0"


def test_the_installed_version_is_not_installed_again(world):
    root, _target, private = world
    _release(root, private, "1.0.0")
    assert packages.install(NAME).ok
    again = packages.install(NAME)
    assert again.ok and again.message.code == "pkg_up_to_date"


@pytest.mark.parametrize("damage, code", [
    ("archive", "pkg_file_mismatch"),
    ("record", "pkg_bad_signature"),
    ("record_signature_missing", "pkg_no_record"),
    ("file_signature_missing", "pkg_file_missing"),
    ("file_signature_of_something_else", "pkg_bad_signature"),
    ("file_missing", "pkg_file_missing"),
])
def test_a_damaged_release_installs_nothing_and_keeps_the_installed_one(world, damage, code):
    root, target, private = world
    _release(root, private, "1.0.0")
    assert packages.install(NAME).ok
    folder = _release(root, private, "1.1.0")
    archive = next(folder.glob("*.tar.gz"))
    if damage == "archive":
        data = bytearray(archive.read_bytes())
        data[-1] ^= 1
        archive.write_bytes(bytes(data))
    elif damage == "record":
        (folder / "eh3d-release.json").write_bytes((folder / "eh3d-release.json").read_bytes() + b" ")
    elif damage == "record_signature_missing":
        (folder / "eh3d-release.json.sig").unlink()
    elif damage == "file_signature_missing":
        Path(f"{archive}.sig").unlink()
    elif damage == "file_signature_of_something_else":
        shutil.copyfile(folder / "eh3d-release.json.sig", f"{archive}.sig")
    else:
        archive.unlink()
    result = packages.install(NAME)
    assert not result.ok and result.message.code == code, result.message
    assert packages.installed(target, NAME).version == "1.0.0"
    assert sorted(path.name for path in (target / NAME).iterdir()) == ["1.0.0", "eh3d-installed.json"]


def test_a_release_signed_with_another_key_is_refused(world, tmp_path):
    root, target, _private = world
    other = tmp_path / "other"
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(other)], check=True, timeout=60)
    _release(root, other, "1.0.0")
    result = packages.install(NAME)
    assert not result.ok and result.message.code == "pkg_bad_signature"
    assert not (target / NAME).exists()


def test_without_the_setting_only_the_built_in_release_key_is_accepted(world):
    root, _target, private = world
    _release(root, private, "1.0.0")
    settings.save_settings(release_signers_file="")
    result = packages.install(NAME)
    assert not result.ok and result.message.code == "pkg_bad_signature"


@pytest.mark.parametrize("changes", [{"record_name": "EH3D-SERVER"}, {"record_version": "9.9.9"}])
def test_a_good_record_of_another_program_or_version_is_refused(world, changes):
    root, _target, private = world
    _release(root, private, "1.0.0", **changes)
    result = packages.install(NAME)
    assert not result.ok and result.message.code == "pkg_record_mismatch"


def test_an_unsigned_newest_release_stops_the_update_instead_of_taking_an_older_one(world):
    root, target, private = world
    _release(root, private, "1.0.0")
    unsigned = _release(root, private, "1.1.0")
    (unsigned / "eh3d-release.json.sig").unlink()
    assert not packages.install(NAME).ok
    assert packages.installed(target, NAME) is None


def test_only_the_package_of_this_architecture_and_what_is_for_any_are_taken(world):
    root, target, private = world
    _release(root, private, "1.0.0", files=[
        ("p-1.0.0-linux-x86_64.tar.gz", "linux-x86_64", {"app/program": b"linux"}),
        ("p-1.0.0-windows-x86_64.zip", "windows-x86_64", {"app/program.exe": b"windows"}),
        ("p-kit-1.0.0.zip", "any", {"kit/part": b"kit"}),
    ])
    assert packages.install(NAME).ok
    found = sorted(path.relative_to(target / NAME / "1.0.0").as_posix() for path in (target / NAME / "1.0.0").rglob("*") if path.is_file())
    assert found == [packages.FILES_LIST, "app/program", "eh3d-release.json", "eh3d-release.json.sig", "kit/part"]


def test_a_release_without_a_package_for_this_computer_is_refused(world):
    root, _target, private = world
    _release(root, private, "1.0.0", files=[("p-1.0.0-windows-x86_64.zip", "windows-x86_64", {"a": b"1"})])
    result = packages.install(NAME)
    assert not result.ok and result.message.code == "pkg_no_arch"


def test_firmware_images_are_copied_whole_after_their_checks(world):
    root, target, private = world
    _release(root, private, "1.0.0", files=[("node-1.0.0-p4-app.bin", "p4", b"\x01\x02"), ("node-1.0.0-p4-complete.bin", "p4", b"\x03")])
    assert packages.install(NAME).ok
    assert (target / NAME / "1.0.0" / "node-1.0.0-p4-app.bin").read_bytes() == b"\x01\x02"


@pytest.mark.parametrize("member", ["../outside", "/absolute", "a/../../outside", "C:/windows"])
def test_a_package_that_would_write_outside_its_folder_is_refused(world, member):
    root, target, private = world
    _release(root, private, "1.0.0", files=[("p-1.0.0.tar.gz", "any", {member: b"x"})])
    result = packages.install(NAME)
    assert not result.ok and result.message.code == "pkg_unsafe_archive"
    assert not (target / NAME).exists()
    assert not (target / "outside").exists()


def test_a_link_inside_a_package_is_refused(tmp_path):
    archive = tmp_path / "p.tar.gz"
    with tarfile.open(archive, "w:gz") as bundle:
        info = tarfile.TarInfo("link")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        bundle.addfile(info)
    with pytest.raises(InstallError):
        packages.unpack(archive, tmp_path / "out")


def test_a_package_bigger_than_the_limit_once_unpacked_is_refused(world):
    root, _target, private = world
    settings.save_settings(packages_max_unpacked_mb=1)
    _release(root, private, "1.0.0", files=[("p-1.0.0.zip", "any", {"big": b"\0" * (2 * 1024 * 1024)})])
    result = packages.install(NAME)
    assert not result.ok and result.message.code == "pkg_unsafe_archive"


def test_releases_are_never_installed_over_a_source_checkout(world):
    root, target, private = world
    _release(root, private, "1.0.0")
    (target / NAME / ".git").mkdir(parents=True)
    result = packages.install(NAME)
    assert not result.ok and result.message.code == "pkg_target_is_checkout"
    assert list((target / NAME).iterdir()) == [target / NAME / ".git"]


def test_a_missing_folder_of_releases_says_so(world, monkeypatch, tmp_path):
    monkeypatch.setenv("EH3D_UPDATER_PACKAGES_ROOT", str(tmp_path / "unplugged share"))
    result = packages.install(NAME)
    assert not result.ok and result.message.code == "pkg_root_missing"


def test_the_source_is_the_folder_of_releases_unless_github_or_a_mirror_is_chosen(monkeypatch):
    monkeypatch.delenv("EH3D_UPDATER_UPDATE_SOURCE")
    assert packages.update_source() == "packages"
    settings.save_settings(source_base_url="https://mirror.example/eh3d")
    assert packages.update_source() == "github"
    settings.save_settings(update_source="packages")
    assert packages.update_source() == "packages"
    settings.save_settings(update_source="github", source_base_url="")
    assert packages.update_source() == "github"
    settings.save_settings(update_source="somewhere")
    assert packages.update_source() == "packages"


def _cli(monkeypatch, *args: str) -> int:
    monkeypatch.setattr(sys, "argv", ["eh3d-updater", "--cli", "--no-log", *args])
    return main.main()


def test_the_command_line_installs_checks_updates_and_refuses_to_go_down(world, monkeypatch, capsys):
    root, target, private = world
    _release(root, private, "1.0.0")
    assert _cli(monkeypatch, "status") == 0
    assert "not installed" in capsys.readouterr().out
    assert _cli(monkeypatch, "install", NAME, "--preview") == 0
    assert not target.exists()
    assert _cli(monkeypatch, "install", NAME) == 0
    assert _cli(monkeypatch, "check") == 0
    _release(root, private, "1.1.0")
    capsys.readouterr()
    assert _cli(monkeypatch, "check") == 10
    assert f"{NAME} 1.0.0 -> 1.1.0" in capsys.readouterr().out
    assert _cli(monkeypatch, "update", NAME) == 0
    assert _cli(monkeypatch, "update", NAME, "--version", "1.0.0") == 1
    assert _cli(monkeypatch, "update", NAME, "--allow-downgrade") == 1
    assert _cli(monkeypatch, "update", NAME, "--version", "1.0.0", "--allow-downgrade") == 0
    capsys.readouterr()
    assert _cli(monkeypatch, "restore-backup", NAME, "--list") == 0
    assert capsys.readouterr().out.split() == ["1.1.0"]
    assert _cli(monkeypatch, "restore-backup", NAME) == 0
    assert packages.installed(target, NAME).version == "1.1.0"
    capsys.readouterr()
    assert _cli(monkeypatch, "status", "--json") == 0
    listed = json.loads(capsys.readouterr().out)
    assert listed["projects"] == [{"name": NAME, "installed_version": "1.1.0", "release_version": "1.1.0", "state": "up-to-date"}]


def test_the_source_command_saves_the_folders(world, monkeypatch, capsys, tmp_path):
    root, _target, _private = world
    monkeypatch.delenv("EH3D_UPDATER_PACKAGES_ROOT")
    monkeypatch.delenv("EH3D_UPDATER_UPDATE_SOURCE")
    assert _cli(monkeypatch, "source", "--packages-root", str(root), "--set", "packages") == 0
    assert packages.packages_root() == root.resolve()
    assert _cli(monkeypatch, "source", "--packages-root", str(tmp_path / "nothing")) == 1
    assert packages.packages_root() == root.resolve()
    capsys.readouterr()
    assert _cli(monkeypatch, "source", "--set", "github") == 0
    assert "Source: github" in capsys.readouterr().out


def test_the_command_line_asks_github_nothing_when_the_source_is_a_folder(world, monkeypatch):
    root, _target, private = world
    _release(root, private, "1.0.0")

    def forbidden(*_args, **_kwargs):
        raise AssertionError("GitHub was asked")

    monkeypatch.setattr(main, "discover_remote_projects", forbidden)
    monkeypatch.setattr(main, "fetch_all", forbidden)
    assert _cli(monkeypatch, "status") == 0
    assert _cli(monkeypatch, "install", NAME) == 0
    assert _cli(monkeypatch, "check") == 0


def test_installs_and_restores_are_lines_of_the_evidence_log(world):
    root, target, private = world
    _release(root, private, "1.0.0")
    assert packages.install(NAME).ok
    assert packages.install(NAME).ok  # already up to date: nothing happened, no line
    _release(root, private, "1.1.0")
    assert packages.install(NAME).ok
    assert packages.restore(NAME).ok
    lines = evidence.read_attempts(target)
    assert [(line["versionBefore"], line["versionAfter"], line["ok"]) for line in lines] == [
        (None, "1.0.0", True), ("1.0.0", "1.1.0", True), ("1.1.0", "1.0.0", True)]
    assert {line["project"] for line in lines} == {NAME}
    assert evidence.verify_chain(target) == []


def test_a_refused_release_is_written_down_and_evidence_reads_the_install_folder(world, monkeypatch, capsys):
    root, target, private = world
    _release(root, private, "1.0.0")
    assert packages.install(NAME).ok
    _release(root, private, "1.1.0", record_version="9.9.9")
    assert not packages.install(NAME).ok
    last = evidence.read_attempts(target)[-1]
    assert (last["ok"], last["versionBefore"], last["versionAfter"]) == (False, "1.0.0", "1.0.0")
    exported = target.parent / "evidence.json"
    assert _cli(monkeypatch, "evidence", "--export", str(exported)) == 0
    assert "Evidence chain intact." in capsys.readouterr().out
    assert len(json.loads(exported.read_text(encoding="utf-8"))["entries"]) == 2
