# =============================================================================
# EH3D-UPDATER - tests/test_data_safety.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""What the person keeps must survive an update or be named, and nothing is claimed that was not checked."""
from __future__ import annotations

import argparse
import shutil
import sys
import threading
from collections import namedtuple
from pathlib import Path

import pytest
from repo_helpers import NAME, entry, git, make_remote

from eh3d_updater import commits, evidence, install, packages, packages_cli
from eh3d_updater import main as main_module
from eh3d_updater.install import install_or_update, list_backups
from test_packages import NAME as PACKAGE
from test_packages import _release, key, world  # noqa: F401 - the fixtures of the signed releases

needs_ssh = pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="ssh-keygen is not installed")
Usage = namedtuple("Usage", "total used free")


@pytest.fixture
def remote(tmp_path: Path, monkeypatch):
    made = make_remote(tmp_path)
    monkeypatch.setattr(install, "github_repo_url", lambda _entry: str(made.bare))
    return made


def _messages(results) -> str:
    return " | ".join(str(result.message) for result in results)


def test_a_local_file_that_the_new_version_replaces_is_named(remote):
    (remote.checkout / "config.json").write_text("mine", encoding="utf-8")
    (remote.checkout / "build").mkdir()
    (remote.checkout / "build" / "data.db").write_text("rows", encoding="utf-8")
    remote.push("1.1.0", "ships a config", {"config.json": "theirs"})
    results = install_or_update(entry(), remote.workspace)
    assert all(result.ok for result in results), _messages(results)
    said = _messages(results)
    assert "config.json" in said and "build/data.db" in said


def test_a_checkout_with_a_stash_is_not_replaced(remote):
    (remote.checkout / "notes.txt").write_text("work", encoding="utf-8")
    git("stash", "push", "-u", cwd=remote.checkout)
    remote.push("1.1.0", "next")
    results = install_or_update(entry(), remote.workspace)
    assert not results[-1].ok and results[-1].message.code == "local_work", _messages(results)
    assert git("stash", "list", cwd=remote.checkout)


def test_a_checkout_with_a_branch_of_its_own_is_not_replaced(remote):
    git("checkout", "-q", "-b", "mine", cwd=remote.checkout)
    (remote.checkout / "notes.txt").write_text("work", encoding="utf-8")
    git("add", "-A", cwd=remote.checkout)
    git("commit", "-q", "-m", "mine", cwd=remote.checkout)
    git("checkout", "-q", "-", cwd=remote.checkout)
    remote.push("1.1.0", "next")
    results = install_or_update(entry(), remote.workspace)
    assert not results[-1].ok and results[-1].message.code == "local_work", _messages(results)


def test_a_checkout_updated_twice_is_not_taken_for_local_work(remote):
    for version in ("1.1.0", "1.2.0"):
        remote.push(version, version)
        results = install_or_update(entry(), remote.workspace)
        assert all(result.ok for result in results), _messages(results)


def test_an_update_without_room_for_the_copy_changes_nothing(remote, monkeypatch):
    remote.push("1.1.0", "next")
    monkeypatch.setattr(install, "disk_usage", lambda _path: Usage(1, 1, 0), raising=False)
    results = install_or_update(entry(), remote.workspace)
    assert not results[-1].ok and results[-1].message.code == "disk_space", _messages(results)
    assert not list_backups(remote.workspace, NAME)


def test_an_attempt_that_is_stopped_is_written_down(remote, monkeypatch):
    def stopped(*_args, **_kwargs):
        raise install.InstallError("stopped by the time limit")

    monkeypatch.setattr(install, "clone_or_pull", stopped)
    assert not install_or_update(entry(), remote.workspace)[-1].ok
    assert [line["ok"] for line in evidence.read_attempts(remote.workspace)] == [False]


def _note(folder: Path, message: str) -> None:
    evidence.record_attempt(folder, project=NAME, before={}, after={}, ok=False, message=message)


def test_runs_that_write_at_the_same_time_keep_the_chain(tmp_path: Path):
    threads = [threading.Thread(target=lambda: [_note(tmp_path, "x") for _ in range(25)]) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert evidence.verify_chain(tmp_path) == []
    assert len(evidence.read_attempts(tmp_path)) == 100


def test_a_cut_line_costs_only_itself(tmp_path: Path):
    for message in ("one", "two", "three"):
        _note(tmp_path, message)
    path = tmp_path / evidence.EVIDENCE_DIRECTORY / evidence.EVIDENCE_FILE
    path.write_bytes(path.read_bytes()[:-40])
    _note(tmp_path, "four")
    assert [line["message"] for line in evidence.read_attempts(tmp_path)] == ["one", "two", "four"]


def test_no_record_is_not_called_intact(tmp_path: Path, capsys):
    assert main_module.cmd_evidence(argparse.Namespace(workspace=str(tmp_path), export=None)) == 0
    assert "intact" not in capsys.readouterr().out


def test_without_a_terminal_nothing_is_changed_unless_it_says_yes(monkeypatch, capsys):
    monkeypatch.delenv("EH3D_UPDATER_ASSUME_YES", raising=False)
    monkeypatch.setattr(sys, "stdin", None)
    assert not packages_cli.confirm(argparse.Namespace(yes=False), "Update", NAME)
    assert "--yes" in capsys.readouterr().err
    assert packages_cli.confirm(argparse.Namespace(yes=True), "Update", NAME)


def test_a_person_who_answers_no_keeps_what_is_installed(remote, monkeypatch):
    class Terminal:
        def isatty(self) -> bool:
            return True

    monkeypatch.delenv("EH3D_UPDATER_ASSUME_YES", raising=False)
    monkeypatch.setattr(sys, "stdin", Terminal())
    monkeypatch.setattr("builtins.input", lambda _prompt: "n")
    assert not packages_cli.confirm(argparse.Namespace(yes=False), "Update", NAME)


def test_the_release_policy_compares_with_the_newest_release_tag(remote):
    git("tag", "v1.0.0", cwd=remote.seed)
    git("tag", "v1.1.0-rc1", cwd=remote.seed)
    git("push", "-q", "origin", "v1.0.0", "v1.1.0-rc1", cwd=remote.seed)
    remote.push("1.0.0", "after the release", {"later.txt": "later"})
    assert commits.latest_release(remote.checkout)[0] == "v1.0.0"
    assert commits.commit_state(remote.checkout, releases=True) == commits.SAME


@needs_ssh
def test_what_the_person_wrote_in_a_release_folder_reaches_the_next_version(world):  # noqa: F811
    root, target, private = world
    first = [(f"{PACKAGE.lower()}-1.0.0-linux-x86_64.tar.gz", "linux-x86_64", {"app/program": b"1", "server.cfg": b"default", "own.cfg": b"old"})]
    second = [(f"{PACKAGE.lower()}-1.1.0-linux-x86_64.tar.gz", "linux-x86_64", {"app/program": b"2", "server.cfg": b"default", "own.cfg": b"new"})]
    _release(root, private, "1.0.0", files=first)
    assert packages.install(PACKAGE).ok
    old = target / PACKAGE / "1.0.0"
    (old / "data").mkdir()
    (old / "data" / "users.json").write_text("users", encoding="utf-8")
    (old / "server.cfg").write_text("mine", encoding="utf-8")
    (old / "own.cfg").write_text("mine too", encoding="utf-8")
    _release(root, private, "1.1.0", files=second)
    result = packages.install(PACKAGE)
    assert result.ok, result.message
    new = target / PACKAGE / "1.1.0"
    assert (new / "data" / "users.json").read_text(encoding="utf-8") == "users"
    assert (new / "server.cfg").read_text(encoding="utf-8") == "mine"
    assert (new / "own.cfg").read_text(encoding="utf-8") == "new"
    assert any("own.cfg" in note for note in result.notes)
    assert (old / "own.cfg").read_text(encoding="utf-8") == "mine too"


@needs_ssh
def test_a_release_without_room_is_refused_before_anything_is_copied(world, monkeypatch):  # noqa: F811
    root, target, private = world
    _release(root, private, "1.0.0")
    monkeypatch.setattr(packages.shutil, "disk_usage", lambda _path: Usage(1, 1, 0))
    result = packages.install(PACKAGE)
    assert not result.ok and result.message.code == "disk_space", result.message
    assert packages.installed(target, PACKAGE) is None
