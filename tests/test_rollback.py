# =============================================================================
# EH3D-UPDATER - tests/test_rollback.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""A new version that does not start never takes the place of the one in use, and an update that is cut is finished or undone at the next run.

The programs are real scripts run in real processes; the releases are signed with a key made for the test."""
from __future__ import annotations

import os
import shutil
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from repo_helpers import NAME as CHECKOUT
from repo_helpers import entry, git, make_remote
from test_packages import NAME, _release, _sign, key, world  # noqa: F401 - the fixtures of the signed releases

from eh3d_updater import install, packages, rollback, settings
from eh3d_updater.registry import ProjectEntry

signed = pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="ssh-keygen is not installed")
PROGRAM = "start.bat" if os.name == "nt" else "start.sh"


def _script(body_nt: str, body_posix: str) -> bytes:
    return f"@echo off\r\n{body_nt}\r\n".encode() if os.name == "nt" else f"#!/bin/sh\n{body_posix}\n".encode()


GOOD = _script("exit /b 0", "exit 0")
BROKEN = _script("echo cannot load 1>&2\r\nexit /b 3", "echo cannot load >&2\nexit 3")
HANGS = _script("ping -n 60 127.0.0.1 >nul", "sleep 60")


def _program_release(root: Path, private: Path, version: str, program: bytes | None) -> None:
    """A signed release for this computer whose archive holds the program (with its exec bit), or only a note when `program` is None."""
    arch = packages.host_arch()
    archive = f"{NAME.lower()}-{version}-{arch}.tar.gz"
    folder = _release(root, private, version, files=[(archive, arch, {"app/note": version.encode()})])
    path = folder / archive
    with tarfile.open(path, "w:gz") as bundle:
        source = folder.parent / "program"
        source.write_bytes(program if program is not None else b"note")
        info = bundle.gettarinfo(str(source), arcname=f"app/{PROGRAM if program is not None else 'note'}")
        info.mode = 0o755
        with open(source, "rb") as reader:
            bundle.addfile(info, reader)
        source.unlink()
    import hashlib
    import json

    record = folder / "eh3d-release.json"
    data = json.loads(record.read_text(encoding="ascii"))
    data["files"][0].update(size=path.stat().st_size, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    record.write_text(json.dumps(data), encoding="ascii")
    for item in (path, record):
        Path(f"{item}.sig").unlink()
        _sign(item, private)


@pytest.fixture
def started(world, monkeypatch):  # noqa: F811 - the fixture
    """The world of signed releases for this computer, with a start check for the project."""
    monkeypatch.setenv("EH3D_UPDATER_PACKAGES_ARCH", packages.host_arch())
    settings.save_settings(start_checks={NAME: [PROGRAM]}, start_timeout_seconds=20)
    root, target, private = world
    _program_release(root, private, "1.0.0", GOOD)
    result = packages.install(NAME)
    assert result.ok, result.message
    return root, target, private


@signed
def test_a_version_that_starts_is_put_in_use(started):
    root, target, private = started
    _program_release(root, private, "1.1.0", GOOD)
    result = packages.install(NAME)
    assert result.ok, result.message
    assert packages.installed(target, NAME).version == "1.1.0"


@signed
@pytest.mark.parametrize("program, reason", [(BROKEN, "ended with 3"), (HANGS, "did not answer within"), (None, "not in the release")])
def test_a_version_that_does_not_start_leaves_the_previous_one_in_use_and_is_kept(started, program, reason):
    root, target, private = started
    settings.save_settings(start_timeout_seconds=2 if program is HANGS else 20)
    _program_release(root, private, "1.1.0", program)
    result = packages.install(NAME)
    assert not result.ok and result.message.code == "pkg_start_failed", result.message
    assert reason in result.message
    assert packages.installed(target, NAME).version == "1.0.0"
    assert not (target / NAME / "1.1.0").exists()
    kept = list((target / NAME / packages.FAILED_FOLDER).iterdir())
    assert len(kept) == 1 and kept[0].name.startswith("1.1.0-")
    assert not list((target / NAME).glob(".staging-*"))


@signed
def test_a_first_installation_that_does_not_start_installs_nothing(world, monkeypatch):  # noqa: F811
    root, target, private = world
    monkeypatch.setenv("EH3D_UPDATER_PACKAGES_ARCH", packages.host_arch())
    settings.save_settings(start_checks={NAME: [PROGRAM]})
    _program_release(root, private, "1.0.0", BROKEN)
    result = packages.install(NAME)
    assert not result.ok and result.message.code == "pkg_start_failed_first", result.message
    assert packages.installed(target, NAME) is None
    assert list((target / NAME / packages.FAILED_FOLDER).iterdir())


@signed
def test_the_start_check_can_be_switched_off(started, monkeypatch):
    root, target, private = started
    monkeypatch.setenv("EH3D_UPDATER_START_CHECK", "0")
    _program_release(root, private, "1.1.0", BROKEN)
    assert packages.install(NAME).ok
    assert packages.installed(target, NAME).version == "1.1.0"


@signed
def test_a_run_cut_during_the_start_check_leaves_the_version_in_use(started, monkeypatch):
    root, target, private = started
    _program_release(root, private, "1.1.0", GOOD)

    def cut(*_args, **_kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(rollback, "run_check", cut)
    with pytest.raises(KeyboardInterrupt):
        packages.install(NAME)
    assert packages.installed(target, NAME).version == "1.0.0"
    monkeypatch.undo()


@signed
def test_a_kept_copy_set_aside_by_a_cut_run_gets_its_folder_back(started):
    root, target, private = started
    project = target / NAME
    (project / "1.0.0").rename(project / "1.0.0.old-deadbeef")
    result = packages.install(NAME)
    assert result.ok and result.message.code == "pkg_up_to_date", result.message
    assert (project / "1.0.0").is_dir()


def test_a_built_in_check_is_not_asked_for_a_project_that_has_none(tmp_path: Path):
    assert rollback.check_release_folder("EH3D-SOMETHING-NEW", "1.0.0", tmp_path, None).program is None


def test_a_program_the_new_release_lost_is_a_failure(tmp_path: Path):
    previous, content = tmp_path / "old", tmp_path / "new"
    name = "eh3d-server.exe" if os.name == "nt" else "eh3d-server"
    (previous / "package").mkdir(parents=True)
    (previous / "package" / name).write_bytes(b"x")
    content.mkdir()
    found = rollback.check_release_folder("EH3D-SERVER", "1.1.0", content, previous)
    assert found.program == "eh3d-server" and found.problem
    assert rollback.check_release_folder("EH3D-SERVER", "1.1.0", content, None).program is None


@pytest.mark.parametrize("value, expected", [(None, rollback.DEFAULT_START_TIMEOUT), (5, 5.0), (0, 60.0), (-1, 60.0), (True, 60.0), ("soon", 60.0), (99999, 60.0)])
def test_the_time_limit_is_configurable_and_a_bad_value_is_the_default(value, expected, monkeypatch):
    monkeypatch.delenv("EH3D_UPDATER_START_TIMEOUT", raising=False)
    if value is not None:
        settings.save_settings(start_timeout_seconds=value)
    assert rollback.start_timeout() == expected


# -- git checkouts ------------------------------------------------------------

def _update(tmp_path: Path, monkeypatch, project: ProjectEntry | None = None):
    remote = make_remote(tmp_path)
    monkeypatch.setattr(install, "github_repo_url", lambda _entry: str(remote.bare))
    remote.push("1.1.0", "second")
    return remote, project or entry()


def _version(path: Path) -> str:
    return (path / "eh3d.project.json").read_text(encoding="utf-8").split('"version": "')[1].split('"')[0]


def test_an_update_whose_start_check_fails_is_undone(tmp_path: Path, monkeypatch):
    remote, project = _update(tmp_path, monkeypatch)
    settings.save_settings(start_checks={CHECKOUT: ["git", "no-such-command"]})
    result = install.clone_or_pull(project, remote.workspace)
    assert not result.ok and result.message.code == "start_rolled_back", result.message
    assert _version(remote.checkout) == "1.0.0"
    assert any(".failed-" in path.name for path in remote.workspace.iterdir())
    assert not list(remote.workspace.glob(".eh3d_updater_rollback-*"))


def test_an_update_that_starts_stays_and_leaves_no_journal(tmp_path: Path, monkeypatch):
    remote, project = _update(tmp_path, monkeypatch)
    settings.save_settings(start_checks={CHECKOUT: ["git", "--version"]})
    result = install.clone_or_pull(project, remote.workspace)
    assert result.ok, result.message
    assert _version(remote.checkout) == "1.1.0"
    assert not list(remote.workspace.glob(".eh3d_updater_rollback-*"))


class _Cut(BaseException):
    """The process dies here: nothing of the updater runs after it."""


@pytest.mark.parametrize("cut_at", ["before_first_rename", "between_renames", "after_renames"])
def test_an_update_cut_at_any_step_is_healed_by_the_next_run(tmp_path: Path, monkeypatch, cut_at):
    remote, project = _update(tmp_path, monkeypatch)
    real_rename = Path.rename

    def rename(self: Path, target):
        first = self == remote.checkout
        second = Path(target) == remote.checkout and ".update-" in self.name
        if first and cut_at == "before_first_rename":
            raise _Cut
        if second and cut_at == "between_renames":
            raise _Cut
        return real_rename(self, target)

    monkeypatch.setattr(Path, "rename", rename)
    if cut_at == "after_renames":
        def die(*_args):
            raise _Cut

        monkeypatch.setattr(rollback, "checkout_problem", die)
    with pytest.raises(_Cut):
        install.clone_or_pull(project, remote.workspace)
    monkeypatch.undo()
    if cut_at == "between_renames":
        assert not remote.checkout.exists()

    done = install.recover_interrupted_promotions(remote.workspace)

    assert remote.checkout.is_dir()
    assert _version(remote.checkout) == ("1.1.0" if cut_at == "after_renames" else "1.0.0")
    assert not list(remote.workspace.glob(".eh3d_updater_rollback-*"))
    if cut_at == "between_renames":
        assert done and "restored" in done[0]


def test_a_cut_update_that_does_not_start_is_undone_by_the_next_run(tmp_path: Path, monkeypatch):
    workspace = tmp_path
    (workspace / CHECKOUT).mkdir()
    (workspace / CHECKOUT / "new").write_text("new", encoding="utf-8")
    backup = workspace / f"{CHECKOUT}.backup-deadbeef"
    backup.mkdir()
    (backup / "old").write_text("old", encoding="utf-8")
    rollback.begin(workspace, CHECKOUT, backup=backup.name, health_url=None)
    rollback.set_phase(workspace, CHECKOUT, rollback.PHASE_PROMOTED)
    settings.save_settings(start_checks={CHECKOUT: ["git", "no-such-command"]})

    done = rollback.recover(workspace)

    assert (workspace / CHECKOUT / "old").is_file() and not backup.exists()
    assert [path for path in workspace.iterdir() if ".failed-" in path.name], done


def test_a_way_back_cut_half_way_is_finished(tmp_path: Path):
    backup = tmp_path / f"{CHECKOUT}.backup-deadbeef"
    backup.mkdir()
    rollback.begin(tmp_path, CHECKOUT, backup=backup.name, health_url=None)
    rollback.set_phase(tmp_path, CHECKOUT, rollback.PHASE_RESTORING)
    rollback.recover(tmp_path)
    assert (tmp_path / CHECKOUT).is_dir() and not backup.exists() and not rollback.journal_path(tmp_path, CHECKOUT).exists()


@pytest.mark.parametrize("text", ["{", "[]", '{"name": "EH3D-EXAMPLE", "backup": "../elsewhere", "health_url": null, "phase": "promoting"}',
                                  '{"name": "EH3D-EXAMPLE", "backup": "EH3D-EXAMPLE.backup-1", "health_url": "http://example.com/", "phase": "promoted"}'])
def test_a_journal_that_cannot_be_trusted_moves_nothing(tmp_path: Path, text):
    (tmp_path / CHECKOUT).mkdir()
    rollback.journal_path(tmp_path, CHECKOUT).write_text(text, encoding="utf-8")
    done = rollback.recover(tmp_path)
    assert done and (tmp_path / CHECKOUT).is_dir() and rollback.journal_path(tmp_path, CHECKOUT).exists()


class _Service(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def service():
    server = HTTPServer(("127.0.0.1", 0), _Service)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def _with_health(port: int) -> ProjectEntry:
    return ProjectEntry(CHECKOUT, "python", "pyproject.toml", r"(\d+)\.(\d+)\.(\d+)", service_port=port, service_health_path="/health")


def test_a_service_that_keeps_answering_keeps_the_update(tmp_path: Path, monkeypatch, service):
    remote, _ = _update(tmp_path, monkeypatch)
    result = install.clone_or_pull(_with_health(service.server_address[1]), remote.workspace)
    assert result.ok and result.message.code == "updated_health", result.message
    # what answered is the program that was already running: it is not taken as proof of the new version
    assert "restart it" in str(result.message) and f":{service.server_address[1]}/health" in str(result.message)
    assert git("status", "--porcelain", cwd=remote.checkout) == ""


def test_a_service_that_was_not_running_does_not_undo_the_update(tmp_path: Path, monkeypatch):
    remote, _ = _update(tmp_path, monkeypatch)
    monkeypatch.setattr(rollback, "BEFORE_TIMEOUT", 0.5)
    result = install.clone_or_pull(_with_health(9), remote.workspace)
    assert result.ok and result.message.code == "updated", result.message


def test_a_service_that_stops_answering_brings_the_previous_version_back(tmp_path: Path, monkeypatch, service):
    remote, _ = _update(tmp_path, monkeypatch)
    settings.save_settings(start_timeout_seconds=1)
    real = rollback.begin

    def stop_then_begin(*args, **kwargs):
        service.shutdown()
        service.server_close()
        real(*args, **kwargs)

    monkeypatch.setattr(rollback, "begin", stop_then_begin)
    result = install.clone_or_pull(_with_health(service.server_address[1]), remote.workspace)
    assert not result.ok and result.message.code == "health_rolled_back", result.message
    assert _version(remote.checkout) == "1.0.0"
