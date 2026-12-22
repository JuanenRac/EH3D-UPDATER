# =============================================================================
# EH3D-UPDATER - tests/test_ci_manifests_source.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The job that reads the manifests of the suite must ask for GitHub as the source, because `status` on the folder of releases needs a folder."""
from __future__ import annotations

from pathlib import Path

from eh3d_updater import packages

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"


def test_the_manifest_job_reads_from_github_not_from_a_folder_of_releases():
    text = WORKFLOW.read_text(encoding="utf-8")
    start = text.index("Read the manifest of every repository of the suite")
    step = text[start:]
    assert "EH3D_UPDATER_UPDATE_SOURCE: github" in step
    assert "--cli status --json" in step


def test_the_source_variable_of_the_job_selects_github(monkeypatch, tmp_path):
    monkeypatch.setenv("EH3D_UPDATER_UPDATE_SOURCE", "github")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert packages.update_source() == packages.SOURCE_GITHUB
