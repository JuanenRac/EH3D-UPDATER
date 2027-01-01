# =============================================================================
# EH3D-UPDATER - tests/test_cut_and_broken.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""What a power cut, a cut answer, a tag changed at the origin or an unexpected error leave behind."""
from __future__ import annotations

import http.client
import os
import time
from pathlib import Path

import pytest
from repo_helpers import NAME, entry, git, make_remote

from eh3d_updater import evidence, install, packages, release_download, rollback
from eh3d_updater.signature import SignaturePolicy, release_candidate


def test_the_state_file_is_on_disk_before_it_takes_the_place_of_the_old_one(tmp_path: Path, monkeypatch):
    forced = []
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda handle: forced.append(handle) or real(handle))
    packages._write_state(tmp_path, "1.0.0", [])
    assert forced


def test_what_a_cut_run_left_is_removed_before_the_next_installation(tmp_path: Path):
    target = tmp_path / "apps"
    stale = target / NAME / ".staging-0a1b2c3d"
    old_download, new_download = target / ".download-old", target / ".download-new"
    for folder in (stale, old_download, new_download):
        folder.mkdir(parents=True)
    long_ago = time.time() - 7 * 86400
    os.utime(old_download, (long_ago, long_ago))
    root = tmp_path / "releases"
    (root / NAME / "release-1.0.0").mkdir(parents=True)
    assert not packages.install(NAME, root, target).ok
    assert not stale.exists() and not old_download.exists()
    assert new_download.is_dir(), "a download that may still be running is not touched"


def test_a_first_installation_that_fails_leaves_its_line(tmp_path: Path):
    target = tmp_path / "apps"
    (tmp_path / "releases").mkdir()
    assert not packages.install(NAME, tmp_path / "releases", target).ok
    assert [line["ok"] for line in evidence.read_attempts(target)] == [False]


def test_a_download_that_never_starts_is_a_failed_result_with_its_line(tmp_path: Path, monkeypatch):
    def cut(_address):
        raise http.client.IncompleteRead(b"")

    monkeypatch.setattr(release_download, "open_url", cut)
    result = release_download.install(NAME, tmp_path / "apps")
    assert not result.ok and NAME in result.message
    assert [line["ok"] for line in evidence.read_attempts(tmp_path / "apps")] == [False]


def test_a_file_cut_in_the_middle_is_an_error_of_the_download(tmp_path: Path, monkeypatch):
    class Cut:
        headers = None

        def read(self, _size):
            raise http.client.IncompleteRead(b"part")

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    monkeypatch.setattr(release_download, "open_url", lambda _address: Cut())
    with pytest.raises(OSError, match="cut"):
        release_download._download("https://github.com/x", tmp_path / "file.bin", 100)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(("answer", "kept"), [("connection refused", True), ("HTTP 503", False)])
def test_after_a_cut_a_service_nobody_started_is_not_proof_that_the_update_fails(tmp_path: Path, monkeypatch, answer, kept):
    checkout, backup = tmp_path / NAME, tmp_path / f"{NAME}.backup-deadbeef"
    for folder, text in ((checkout, "new"), (backup, "old")):
        folder.mkdir()
        (folder / "which").write_text(text, encoding="utf-8")
    rollback.begin(tmp_path, NAME, backup=backup.name, health_url="http://127.0.0.1:9/health")
    rollback.set_phase(tmp_path, NAME, rollback.PHASE_PROMOTED)
    monkeypatch.setattr(rollback, "wait_for_service", lambda _url, limit=None: answer)
    done = rollback.recover(tmp_path)
    assert (checkout / "which").read_text(encoding="utf-8") == ("new" if kept else "old"), done
    if kept:
        assert "could not be checked" in done[0] and backup.is_dir()


def _published(tmp_path: Path, *tags: str):
    made = make_remote(tmp_path)
    for tag in tags:
        git("tag", "-a", tag, "-m", tag, cwd=made.seed)
        git("push", "origin", tag, cwd=made.seed)
    git("fetch", "--tags", "origin", cwd=made.checkout)
    return made


def test_a_tag_moved_at_the_origin_is_said_and_not_called_a_network_failure(tmp_path: Path):
    made = _published(tmp_path, "v1.0.0")
    made.push("1.1.0", "more work")
    git("tag", "-f", "-a", "v1.0.0", "-m", "moved", cwd=made.seed)
    git("push", "-f", "origin", "v1.0.0", cwd=made.seed)
    refused = install._fetch_candidate(made.checkout, SignaturePolicy(True, release_tags=True), capture=True)
    assert not refused.ok and "v1.0.0 changed at the origin" in refused.message


def test_a_tag_taken_back_at_the_origin_is_not_offered(tmp_path: Path):
    made = _published(tmp_path, "v1.0.0", "v1.1.0")
    git("push", "origin", ":refs/tags/v1.1.0", cwd=made.seed)
    refused = str(release_candidate(made.checkout, SignaturePolicy(True, release_tags=True)))
    assert "v1.0.0" in refused and "v1.1.0" not in refused


def test_an_action_that_breaks_does_not_leave_the_window_busy(tmp_path: Path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QCoreApplication

    from eh3d_updater import qt_gui
    from eh3d_updater.detect import LocalStatus

    QCoreApplication.instance() or QCoreApplication([])

    def offline():
        raise RuntimeError("offline in tests")

    class Now:
        def __init__(self, target, **_kwargs):
            self.target = target

        def start(self):
            self.target()

    def broken(*_args, **_kwargs):
        raise KeyError("boom")

    monkeypatch.setattr(qt_gui, "discover_remote_projects", offline)
    monkeypatch.setattr(qt_gui, "fetch_all", lambda entries: {})
    bridge = qt_gui.UpdaterBridge(tmp_path)
    bridge._busy = False
    monkeypatch.setattr(qt_gui.threading, "Thread", Now)
    monkeypatch.setattr(bridge, "_run_action", broken)
    bridge._locals = [LocalStatus(entry=entry(), path=tmp_path / NAME, installed=False, version=None)]
    bridge._selected = NAME
    bridge.performSelected("install", False)
    assert not bridge._busy
    assert any("boom" in str(step["detail"]) for step in bridge._operation_steps), "the step that stopped says why"
