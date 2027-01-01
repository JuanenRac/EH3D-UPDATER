# =============================================================================
# EH3D-UPDATER - tests/test_killed_and_repaired.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""An update whose process really dies at each step of the swap, and an installed release with damaged files that is checked and put in place again."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from repo_helpers import NAME, entry, make_remote
from test_packages import NAME as PACKAGE
from test_packages import _release, key, world  # noqa: F401 - fixtures

from eh3d_updater import install, main, packages

_CHILD = """
import os, sys
from pathlib import Path
from eh3d_updater import install, rollback, settings
from repo_helpers import entry

settings.SETTINGS_PATH = Path(sys.argv[2])
install.github_repo_url = lambda _entry: sys.argv[4]
die_after, seen, armed = int(sys.argv[3]), [0], []

def dies(real, arms=False):
    def step(*args, **kwargs):
        result = real(*args, **kwargs)
        if arms:
            armed.append(True)
        if armed:
            seen[0] += 1
            if seen[0] == die_after:
                os._exit(9)
        return result
    return step

rollback.begin = dies(rollback.begin, arms=True)
rollback.set_phase = dies(rollback.set_phase)
rollback.end = dies(rollback.end)
Path.rename = dies(Path.rename)
install.install_or_update(entry(), Path(sys.argv[1]))
"""


def _version(checkout: Path) -> str:
    return json.loads((checkout / "eh3d.project.json").read_text(encoding="utf-8"))["version"]


# begin, the checkout set aside, the new copy in its place, the phase written, the journal removed
@pytest.mark.parametrize("step", [1, 2, 3, 4, 5])
def test_a_process_killed_at_a_step_of_the_swap_leaves_a_checkout_that_can_be_updated(tmp_path: Path, monkeypatch, step):
    made = make_remote(tmp_path)
    made.push("1.1.0", "second")
    monkeypatch.setattr(install, "github_repo_url", lambda _entry: str(made.bare))
    settings_file = tmp_path / "settings.json"
    settings_file.write_text('{"allow_foreign_origin": true}', encoding="utf-8")
    here = Path(__file__).resolve()
    environment = {**os.environ, "PYTHONPATH": os.pathsep.join([str(here.parents[1] / "src"), str(here.parent)])}
    child = subprocess.run([sys.executable, "-c", _CHILD, str(made.workspace), str(settings_file), str(step), str(made.bare)],
                           capture_output=True, text=True, env=environment, timeout=300)
    assert child.returncode == 9, f"the process did not die at step {step}: {child.stdout}{child.stderr}"
    install.recover_interrupted_promotions(made.workspace)
    assert made.checkout.is_dir() and _version(made.checkout) in ("1.0.0", "1.1.0")
    result = install.install_or_update(entry(), made.workspace)
    assert result[-1].ok, result[-1].message
    assert _version(made.checkout) == "1.1.0"


def _cli(*arguments: str) -> int:
    args = main.build_parser().parse_args(list(arguments))
    return args.func(args)


_PACKAGE_CHILD = """
import os, sys
from pathlib import Path
from eh3d_updater import packages, rollback, settings

settings.SETTINGS_PATH = Path(sys.argv[1])
die_after, seen = int(sys.argv[2]), [0]

def dies(real):
    def step(*args, **kwargs):
        result = real(*args, **kwargs)
        seen[0] += 1
        if seen[0] == die_after:
            os._exit(9)
        return result
    return step

Path.rename = dies(Path.rename)
rollback.write_json = dies(rollback.write_json)
if sys.argv[3] == "restore":
    packages.restore(sys.argv[4])
else:
    packages.install(sys.argv[4])
"""


# an update: the new version takes its place, then the record says so; going back: the record alone
@pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="ssh-keygen is not installed")
@pytest.mark.parametrize(("action", "step"), [("install", 1), ("install", 2), ("restore", 1)])
def test_a_killed_update_of_a_package_leaves_a_version_in_use_and_the_next_run_finishes(world, tmp_path, action, step):  # noqa: F811 - the fixture
    from eh3d_updater import settings

    root, target, private = world
    _release(root, private, "0.1.0")
    assert packages.install(PACKAGE).ok
    _release(root, private, "0.2.0")
    if action == "restore":
        assert packages.install(PACKAGE).ok
    environment = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    child = subprocess.run([sys.executable, "-c", _PACKAGE_CHILD, str(settings.SETTINGS_PATH), str(step), action, PACKAGE],
                           capture_output=True, text=True, env=environment, timeout=300)
    assert child.returncode == 9, f"the process did not die at step {step}: {child.stdout}{child.stderr}"
    assert packages.installed(target, PACKAGE).version in ("0.1.0", "0.2.0")
    assert packages.install(PACKAGE).ok
    assert packages.installed(target, PACKAGE).version == "0.2.0"
    assert not list((target / PACKAGE).glob(".staging-*"))


@pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="ssh-keygen is not installed")
def test_check_with_a_state_file_that_cannot_be_read_and_nothing_to_compare_is_not_up_to_date(world, capsys):  # noqa: F811 - the fixture
    _root, target, _private = world
    (target / PACKAGE).mkdir(parents=True)
    (target / PACKAGE / packages.STATE_FILE).write_text("{", encoding="utf-8")
    assert _cli("check") == 11
    assert "state file cannot be read" in capsys.readouterr().err


@pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="ssh-keygen is not installed")
def test_a_damaged_installation_is_found_and_put_in_place_again(world, capsys):  # noqa: F811 - the fixture
    root, target, private = world
    _release(root, private, "0.1.0")
    assert packages.install(PACKAGE).ok
    program = target / PACKAGE / "0.1.0" / "app" / "program"
    (program.parent / "mine.ini").write_text("kept", encoding="utf-8")
    assert _cli("verify", PACKAGE) == 0
    program.write_text("damaged", encoding="utf-8")
    capsys.readouterr()
    assert _cli("verify", PACKAGE) == 1
    assert "CHANGED app/program" in capsys.readouterr().out
    assert _cli("update", PACKAGE, "--reinstall", "--yes") == 0, capsys.readouterr().out
    assert program.read_text(encoding="utf-8") == "0.1.0"
    assert (program.parent / "mine.ini").read_text(encoding="utf-8") == "kept"
    assert packages.installed(target, PACKAGE).previous == ()
    aside = list((target / PACKAGE).glob("0.1.0.old-*"))
    assert len(aside) == 1 and (aside[0] / "app" / "program").read_text(encoding="utf-8") == "damaged"
    program.unlink()
    capsys.readouterr()
    assert _cli("verify", PACKAGE) == 1
    assert "MISSING app/program" in capsys.readouterr().out
