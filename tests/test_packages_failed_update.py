# =============================================================================
# EH3D-UPDATER - tests/test_packages_failed_update.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""An update from the folder of releases that fails at any step leaves the version in use as it was, no staging folder behind,
and the next run finishes it. The releases are signed with the SSH key the tests make."""
from __future__ import annotations

from pathlib import Path

import pytest

from eh3d_updater import packages
from test_packages import NAME, _program, _release, key, world  # noqa: F401 - `key` and `world` are fixtures

_STEPS = ("read_record", "fetch_file", "unpack", "_write_state", "content_rename")


def _break(monkeypatch, step: str) -> None:
    def fail(*_args, **_kwargs):
        raise OSError(f"injected at {step}")

    if step != "content_rename":
        monkeypatch.setattr(packages, step, fail)
        return
    real = Path.rename

    def rename(self: Path, target):
        if self.name == "content":
            fail()
        return real(self, target)

    monkeypatch.setattr(Path, "rename", rename)


@pytest.mark.parametrize("step", _STEPS)
def test_a_failed_update_keeps_the_version_in_use_and_the_next_run_finishes_it(world, monkeypatch, step: str) -> None:  # noqa: F811
    root, target, private = world
    _release(root, private, "1.0.0")
    assert packages.install(NAME).ok
    _release(root, private, "1.1.0")
    with monkeypatch.context() as broken:
        _break(broken, step)
        result = packages.install(NAME)
    assert not result.ok and "injected" in result.message
    assert packages.installed(target, NAME).version == "1.0.0"
    assert _program(target, "1.0.0") == "1.0.0"
    assert not list((target / NAME).glob(".staging-*"))
    assert packages.install(NAME).ok
    assert packages.installed(target, NAME).version == "1.1.0"
    assert packages.restore(NAME).ok
    assert packages.installed(target, NAME).version == "1.0.0"


def test_a_copy_set_aside_goes_back_when_the_new_one_cannot_take_its_place(world, monkeypatch) -> None:  # noqa: F811
    root, target, private = world
    _release(root, private, "1.0.0")
    assert packages.install(NAME).ok
    _release(root, private, "1.1.0")
    assert packages.install(NAME).ok
    assert packages.restore(NAME).ok
    # 1.0.0 is in use and 1.1.0 is kept: installing 1.1.0 again sets the kept copy aside first
    with monkeypatch.context() as broken:
        _break(broken, "content_rename")
        assert not packages.install(NAME).ok
    assert packages.installed(target, NAME).version == "1.0.0"
    assert _program(target, "1.1.0") == "1.1.0"
    assert not list((target / NAME).glob("1.1.0.old-*"))
