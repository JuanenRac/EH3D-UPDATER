# =============================================================================
# EH3D-UPDATER - tests/test_dependency_pins.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Every dependency taken from a git address is fixed to a full commit: an install must be reproducible and must not run whatever a branch holds that day."""
from __future__ import annotations

import re
from pathlib import Path

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"
GIT_DEPENDENCY = re.compile(r"git\+https://[^\s\"'#]+?\.git@([^\s\"'#]+)")


def test_the_pattern_sees_a_dependency_taken_from_a_branch():
    """Today no dependency comes from git, so the check below looks at nothing: this one shows that it would catch one."""
    assert GIT_DEPENDENCY.findall('"pkg @ git+https://example.invalid/pkg.git@main",') == ["main"]


def test_every_git_dependency_is_fixed_to_a_full_commit():
    text = PYPROJECT.read_text(encoding="utf-8")
    found = GIT_DEPENDENCY.findall(text)
    for reference in found:
        assert re.fullmatch(r"[0-9a-f]{40}", reference), f"{reference!r} is not a full commit hash"
