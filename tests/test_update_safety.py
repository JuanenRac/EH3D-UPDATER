# =============================================================================
# EH3D-UPDATER - tests/test_update_safety.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Ways in which an update, a restore or a check could lose what the person keeps or say something that is not true."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

import pytest
from repo_helpers import NAME, entry, git, make_remote, manifest_text

from eh3d_updater import install, packages, packages_cli, settings
from eh3d_updater import main as main_module
from eh3d_updater.install import InstallResult, install_or_update, list_backups, restore_backup
from eh3d_updater.messages import coded
from eh3d_updater.github_client import RemoteStatus
from eh3d_updater.version_parse import Version


@pytest.fixture
def remote(tmp_path: Path, monkeypatch):
    made = make_remote(tmp_path)
    monkeypatch.setattr(install, "github_repo_url", lambda _entry: str(made.bare))
    return made


def _without_scripts(made) -> None:
    for name in ("build-test.bat", "build-test.sh"):
        (made.seed / name).unlink(missing_ok=True)


# --- a repository with no build check ----------------------------------------

def test_a_repository_without_a_build_check_is_refused_unless_the_person_accepts_it(remote):
    _without_scripts(remote)
    head = remote.push("1.1.0", "no scripts")
    results = install_or_update(entry(), remote.workspace)
    assert not results[-1].ok
    assert git("rev-parse", "HEAD", cwd=remote.checkout) != head


def test_a_repository_without_a_build_check_is_updated_when_the_person_accepts_it(remote):
    settings.save_settings(validation_unavailable="accept")
    _without_scripts(remote)
    head = remote.push("1.1.0", "no scripts")
    results = install_or_update(entry(), remote.workspace)
    assert all(result.ok for result in results), [result.message for result in results]
    assert git("rev-parse", "HEAD", cwd=remote.checkout) == head
    assert len(list_backups(remote.workspace, NAME)[NAME]) == 1


# --- what the program writes while the new version is built ------------------

def test_what_is_written_during_the_build_reaches_the_new_version(remote, monkeypatch):
    (remote.checkout / "data.json").write_text("old", encoding="utf-8")
    remote.push("1.1.0", "next")

    def building(path: Path, *, progress=None) -> InstallResult:
        (remote.checkout / "data.json").write_text("written while building", encoding="utf-8")
        (remote.checkout / "store").mkdir()
        (remote.checkout / "store" / "new.db").write_text("made while building", encoding="utf-8")
        return InstallResult(True, coded("script_ok", script="build-test"))

    monkeypatch.setattr(install, "_run_build_script_at", building)
    (result,) = install_or_update(entry(), remote.workspace)
    assert result.ok, result.message
    assert (remote.checkout / "data.json").read_text(encoding="utf-8") == "written while building"
    assert (remote.checkout / "store" / "new.db").read_text(encoding="utf-8") == "made while building"


# --- repeating an update ------------------------------------------------------

def test_repeating_an_update_with_nothing_new_keeps_the_earlier_version(remote):
    remote.push("1.1.0", "next")
    for _ in range(3):
        results = install_or_update(entry(), remote.workspace)
        assert all(result.ok for result in results), [result.message for result in results]
    versions = [(folder / "eh3d.project.json").read_text(encoding="utf-8") for folder in list_backups(remote.workspace, NAME)[NAME]]
    assert len(versions) == 1 and '"version": "1.0.0"' in versions[0]


# --- a first installation that runs out of time ------------------------------

def test_a_first_installation_that_runs_out_of_time_leaves_nothing(tmp_path: Path, monkeypatch):
    made = make_remote(tmp_path, clone=False)
    monkeypatch.setattr(install, "github_repo_url", lambda _entry: str(made.bare))

    def stopped(path: Path, *, progress=None) -> InstallResult:
        raise install.InstallError(coded("timed_out", tool="cmd", seconds=2))

    monkeypatch.setattr(install, "_run_build_script_at", stopped)
    results = install_or_update(entry(), made.workspace)
    assert not results[-1].ok
    assert not made.checkout.exists()


# --- the output of a build ----------------------------------------------------

def test_output_that_the_code_page_cannot_read_is_still_shown(tmp_path: Path):
    code = "import sys; sys.stdout.buffer.write('ERROR: \u00cdNDICE \u2550 \u00c1ngel '.encode('utf-8') + bytes([0xff, 0x81]))"
    done = install._run([sys.executable, "-c", code], tmp_path, capture_output=True, timeout=30)
    assert "ERROR: \u00cdNDICE \u2550 \u00c1ngel" in done.stdout


@pytest.mark.skipif(os.name != "nt", reason="the way cmd reads a path is a Windows matter")
def test_a_build_check_runs_in_a_folder_whose_name_has_an_ampersand(tmp_path: Path):
    folder = tmp_path / "a&b"
    folder.mkdir()
    (folder / "build-test.bat").write_text("@echo off\r\necho built\r\nexit /b 0\r\n", encoding="utf-8")
    result = install._run_build_script_at(folder, progress=lambda *_: None)
    assert result.ok, result.output


# --- a folder of data kept elsewhere -----------------------------------------

def _link_folder(link: Path, target: Path) -> None:
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True, timeout=60)
    else:
        os.symlink(target, link, target_is_directory=True)


def test_a_linked_data_folder_is_still_a_link_after_an_update(remote, tmp_path: Path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "kept.txt").write_text("v1", encoding="utf-8")
    _link_folder(remote.checkout / "data", elsewhere)
    remote.push("1.1.0", "next")
    results = install_or_update(entry(), remote.workspace)
    assert all(result.ok for result in results), [result.message for result in results]
    (remote.checkout / "data" / "kept.txt").write_text("v2", encoding="utf-8")
    assert (elsewhere / "kept.txt").read_text(encoding="utf-8") == "v2"


# --- restoring and cleaning kept installations --------------------------------

def _installation(folder: Path, version: str) -> Path:
    folder.mkdir()
    (folder / "eh3d.project.json").write_text(manifest_text(version), encoding="utf-8")
    return folder


def test_a_restore_that_is_cut_between_its_two_renames_is_undone(tmp_path: Path, monkeypatch):
    _installation(tmp_path / NAME, "2.0.0")
    backup = _installation(tmp_path / f"{NAME}.backup-00000001", "1.0.0")
    real_rename = Path.rename

    def cut(self: Path, target):
        if self == backup:
            raise KeyboardInterrupt
        return real_rename(self, target)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", cut)
        with pytest.raises(KeyboardInterrupt):
            restore_backup(NAME, tmp_path)
    assert not (tmp_path / NAME).exists()
    install.recover_interrupted_promotions(tmp_path)
    assert '"version": "2.0.0"' in (tmp_path / NAME / "eh3d.project.json").read_text(encoding="utf-8")


def test_cleaning_without_a_number_keeps_the_installations_of_the_setting(tmp_path: Path, capsys):
    for number in ("00000001", "00000002"):
        _installation(tmp_path / f"{NAME}.backup-{number}", "1.0.0")
    parsed = main_module.build_parser().parse_args(["clean-backups", "--workspace", str(tmp_path)])
    assert parsed.func(parsed) == 0
    assert len(list_backups(tmp_path, NAME)[NAME]) == 2
    assert str(tmp_path) in capsys.readouterr().out
    parsed = main_module.build_parser().parse_args(["clean-backups", "--workspace", str(tmp_path), "--keep", "0"])
    assert parsed.func(parsed) == 0
    assert not list_backups(tmp_path, NAME)


# --- a check that could not compare ------------------------------------------

def _check_args(workspace: Path, **overrides) -> argparse.Namespace:
    values = {"workspace": str(workspace), "notify": False, "quiet": False, "profile": None}
    values.update(overrides)
    return argparse.Namespace(**values)


def test_a_check_that_could_not_reach_the_remote_does_not_say_up_to_date(tmp_path: Path, monkeypatch, capsys):
    made = make_remote(tmp_path)
    monkeypatch.setattr(main_module, "fetch_all", lambda entries: {NAME: RemoteStatus(entry=entry(), version=None, error="no network")})
    for quiet in (False, True):
        assert main_module.cmd_check(_check_args(made.workspace, quiet=quiet)) == 11
        shown = capsys.readouterr()
        assert "up to date" not in shown.out
        assert NAME in shown.err


def test_an_update_found_wins_over_a_project_that_could_not_be_compared(tmp_path: Path, monkeypatch, capsys):
    made = make_remote(tmp_path)
    other = _installation(made.workspace / "EH3D-OTHER", "1.0.0")
    (other / "eh3d.project.json").write_text(manifest_text("1.0.0", "EH3D-OTHER"), encoding="utf-8")
    monkeypatch.setattr(main_module, "fetch_all", lambda entries: {NAME: RemoteStatus(entry=entry(), version=Version.from_string("1.2.0"))})
    assert main_module.cmd_check(_check_args(made.workspace)) == 10
    assert "EH3D-OTHER" in capsys.readouterr().err


@pytest.mark.parametrize("state_file", [None, "{"])
def test_a_check_with_no_release_to_compare_with_does_not_say_up_to_date(tmp_path: Path, monkeypatch, capsys, state_file):
    releases, apps = tmp_path / "releases", tmp_path / "apps"
    releases.mkdir()
    (apps / NAME / "1.0.0").mkdir(parents=True)
    (apps / NAME / packages.STATE_FILE).write_text(state_file or '{"format": 1, "name": "%s", "version": "1.0.0", "previous": []}' % NAME, encoding="utf-8")
    monkeypatch.setenv("EH3D_UPDATER_UPDATE_SOURCE", "packages")
    monkeypatch.setenv("EH3D_UPDATER_PACKAGES_ROOT", str(releases))
    monkeypatch.setenv("EH3D_UPDATER_PACKAGES_DIR", str(apps))
    assert packages_cli.check(_check_args(apps)) == 11
    shown = capsys.readouterr()
    assert "up to date" not in shown.out
    assert NAME in shown.err
