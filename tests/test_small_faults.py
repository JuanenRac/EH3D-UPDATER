# =============================================================================
# EH3D-UPDATER - tests/test_small_faults.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""What is saved, recovered, shown and handed to a project's script is what the program says."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from repo_helpers import NAME, entry, git, make_remote

from eh3d_updater import install, packages, rollback, settings
from eh3d_updater import main as main_module
from eh3d_updater.signature import SignaturePolicy, release_candidate


def _run_cli(*arguments: str) -> int:
    args = main_module.build_parser().parse_args(list(arguments))
    return args.func(args)


@pytest.mark.parametrize("command", [("signature", "--set", "require"), ("source", "--set", "github")])
def test_a_choice_that_could_not_be_saved_is_not_reported_as_saved(tmp_path: Path, monkeypatch, capsys, command):
    monkeypatch.delenv("EH3D_UPDATER_REQUIRE_SIGNED", raising=False)
    monkeypatch.delenv("EH3D_UPDATER_UPDATE_SOURCE", raising=False)
    (tmp_path / "a-file").write_text("", encoding="utf-8")
    monkeypatch.setattr(settings, "SETTINGS_PATH", tmp_path / "a-file" / "settings.json")
    assert _run_cli(*command) == 1
    assert "Saved" not in capsys.readouterr().out


def test_saving_one_value_does_not_erase_a_settings_file_that_does_not_read(tmp_path: Path, monkeypatch):
    path = tmp_path / "settings.json"
    path.write_text('{"workspace_root": "kept",', encoding="utf-8")
    monkeypatch.setattr(settings, "SETTINGS_PATH", path)
    assert settings.save_settings(lang="es")
    assert "kept" in (tmp_path / "settings.json.unreadable").read_text(encoding="utf-8")
    assert json.loads(path.read_text(encoding="utf-8")) == {"lang": "es"}


def test_a_damaged_state_file_is_not_read_as_not_installed(tmp_path: Path):
    for version in ("1.9.0", "1.10.0"):
        (tmp_path / NAME / version).mkdir(parents=True)
    (tmp_path / NAME / packages.STATE_FILE).write_text("{", encoding="utf-8")
    found = packages.installed(tmp_path, NAME)
    assert found is not None
    assert (found.version, found.previous) == ("1.10.0", ("1.9.0",))


def test_an_update_cut_between_its_renames_is_recovered_before_asking_whether_it_is_installed(tmp_path: Path, monkeypatch, capsys):
    made = make_remote(tmp_path)
    backup = made.workspace / f"{NAME}.backup-deadbeef"
    rollback.begin(made.workspace, NAME, backup=backup.name, health_url=None)
    made.checkout.rename(backup)
    ran = []
    monkeypatch.setattr(main_module, "discover_remote_projects", lambda: SimpleNamespace(projects=[SimpleNamespace(entry=entry())]))
    monkeypatch.setattr(main_module, "install_or_update", lambda *a, **k: ran.append(a) or [install.InstallResult(True, "ok")])
    assert _run_cli("update", NAME, "--workspace", str(made.workspace)) == 0, capsys.readouterr().err
    assert ran and made.checkout.is_dir()


def test_a_release_candidate_tag_is_not_taken_for_a_release(tmp_path: Path):
    made = make_remote(tmp_path)
    for tag in ("v1.9.0", "v1.10.0", "v1.10.0-rc1", "v2"):
        git("tag", tag, cwd=made.checkout)
        git("push", "origin", tag, cwd=made.checkout)
    refused = str(release_candidate(made.checkout, SignaturePolicy(True, release_tags=True)))
    assert "v1.10.0" in refused and "rc1" not in refused


def test_the_scripts_of_a_project_do_not_receive_the_github_token(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "not-a-real-token")
    monkeypatch.setenv("GH_TOKEN", "not-a-real-token")
    code = "import os; print(os.environ.get('GITHUB_TOKEN'), os.environ.get('GH_TOKEN'))"
    result = install._run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True)
    assert result.stdout.split() == ["None", "None"]


def test_the_preview_names_a_changed_test_script(tmp_path: Path):
    made = make_remote(tmp_path)
    made.push("1.1.0", "change the checks", {"test.sh": "#!/bin/sh\n", "test.bat": "@echo off\r\n"})
    preview = install.preview_update(entry(), made.workspace)
    assert {"test.sh", "test.bat"} <= set(preview.changed_scripts)


def test_the_notes_panel_follows_the_selection():
    pytest.importorskip("PySide6")
    from eh3d_updater.qt_gui import UpdaterBridge

    meta = UpdaterBridge.staticMetaObject
    index = meta.indexOfProperty("selectedNotes")
    assert index >= 0
    assert bytes(meta.property(index).notifySignal().name()) == b"selectionChanged"


@pytest.mark.skipif(os.name != "nt", reason="run.bat is the Windows launcher")
def test_run_bat_hands_back_the_exit_code_of_the_program():
    launcher = Path(__file__).resolve().parents[1] / "run.bat"
    done = subprocess.run(
        ["cmd", "/c", str(launcher), "--cli", "no-such-command"],
        capture_output=True, env={**os.environ, "CI": "1"}, stdin=subprocess.DEVNULL, timeout=120,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert done.returncode == 2


def test_the_folder_is_not_changed_while_work_is_running(tmp_path: Path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QCoreApplication

    from eh3d_updater import qt_gui

    QCoreApplication.instance() or QCoreApplication([])

    def offline():
        raise RuntimeError("offline in tests")

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setattr(qt_gui, "discover_remote_projects", offline)
    monkeypatch.setattr(qt_gui, "fetch_all", lambda entries: {})
    bridge = qt_gui.UpdaterBridge(tmp_path)
    bridge._busy = True
    bridge.setWorkspaceUrl(str(tmp_path / "elsewhere"))
    assert bridge._workspace_root == tmp_path
