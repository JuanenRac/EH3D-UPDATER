# =============================================================================
# EH3D-UPDATER - tests/test_said_and_shown.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""What the window, the command line and the check of this repository say, and in which language."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from repo_helpers import NAME, manifest_text

from eh3d_updater import i18n, install, main, packages
from eh3d_updater.messages import localize

ROOT = Path(__file__).resolve().parents[1]


def test_the_spanish_texts_keep_their_accents():
    wrong = re.compile(r"\b(accion|actualizacion|atencion|comprobacion|conexion|confirmacion|instalacion|mas|ningun|validacion|raiz)\b", re.IGNORECASE)
    found = {key: text for key, text in i18n.TRANSLATIONS["es"].items() if wrong.search(text)}
    assert not found


def test_the_answer_of_restore_backup_is_in_the_language_of_the_window(tmp_path: Path):
    result = install.restore_backup(NAME, tmp_path)
    assert not result.ok and result.message.startswith("no kept previous installation")
    assert localize("es", result.message).startswith("no hay ninguna instalación anterior")


def test_the_window_names_a_folder_it_left_out(tmp_path: Path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QCoreApplication

    from eh3d_updater import qt_gui

    QCoreApplication.instance() or QCoreApplication([])
    (tmp_path / "EH3D-BROKEN").mkdir()
    (tmp_path / "EH3D-BROKEN" / "eh3d.project.json").write_text("{", encoding="utf-8")
    (tmp_path / NAME).mkdir()
    (tmp_path / NAME / "eh3d.project.json").write_text(manifest_text("1.0.0", NAME), encoding="utf-8")
    bridge = qt_gui.UpdaterBridge(tmp_path)
    bridge._busy = False
    bridge.refresh(True)
    assert any("EH3D-BROKEN" in line for line in bridge._activity)


def test_an_empty_folder_of_releases_points_at_the_other_source(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setenv("EH3D_UPDATER_UPDATE_SOURCE", "packages")
    monkeypatch.setenv("EH3D_UPDATER_PACKAGES_ROOT", str(tmp_path))
    monkeypatch.setenv("EH3D_UPDATER_PACKAGES_DIR", str(tmp_path / "apps"))
    args = main.build_parser().parse_args(["status"])
    assert args.func(args) == 0
    assert "source --set releases" in capsys.readouterr().out
    missing = packages.install(NAME, tmp_path / "nowhere", tmp_path / "apps")
    assert not missing.ok and "source --set releases" in missing.message


def test_a_build_check_without_pytest_says_the_tests_did_not_run(tmp_path: Path):
    (tmp_path / "tools").mkdir()
    (tmp_path / "tests").mkdir()
    shutil.copy2(ROOT / "tools" / "build_test.py", tmp_path / "tools" / "build_test.py")
    (tmp_path / "eh3d.project.json").write_text(json.dumps({"name": "X", "stack": "python"}), encoding="utf-8")
    # a pytest of its own in the folder that stands first, which says it is not there
    (tmp_path / "src" / "pytest").mkdir(parents=True)
    (tmp_path / "src" / "pytest" / "__init__.py").write_text("", encoding="utf-8")
    (tmp_path / "src" / "pytest" / "__main__.py").write_text("raise SystemExit(1)\n", encoding="utf-8")
    done = subprocess.run([sys.executable, str(tmp_path / "tools" / "build_test.py")], capture_output=True, text=True, timeout=300,
                          env={**os.environ, "PYTHONPATH": ""}, cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    assert "tests=NOT_RUN" in done.stdout.strip().splitlines()[-1]
