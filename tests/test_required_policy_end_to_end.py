# =============================================================================
# EH3D-UPDATER - tests/test_required_policy_end_to_end.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The strict signature policies from the command line to the disk, with SSH keys made by the test: the choice is saved with
`signature --set`, a project is installed and updated with `install`/`update`, a refused or failed update leaves the version in use
untouched, and the kept installation comes back with `restore-backup`. No key of the computer or of the project is read."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from eh3d_updater import install, main as main_module, settings
from repo_helpers import NAME, Remote, entry, git, make_remote
from test_release_tags import _key, _tag, needs_ssh_keygen

pytestmark = needs_ssh_keygen

GOOD_BUILD = {"build-test.sh": "#!/bin/sh\necho built\nexit 0\n", "build-test.bat": "@echo off\r\necho built\r\nexit /b 0\r\n"}
BROKEN_BUILD = {"build-test.sh": "#!/bin/sh\nexit 1\n", "build-test.bat": "@echo off\r\nexit /b 1\r\n"}


@pytest.fixture
def world(tmp_path: Path, monkeypatch) -> Remote:
    """A remote on disk that the command line takes for the repository on GitHub, with the policy read from the settings file only."""
    monkeypatch.delenv("EH3D_UPDATER_REQUIRE_SIGNED", raising=False)
    remote = make_remote(tmp_path, clone=False)
    monkeypatch.setattr(install, "github_repo_url", lambda _entry: str(remote.bare))
    found = SimpleNamespace(projects=[SimpleNamespace(entry=entry(), version=None)])
    monkeypatch.setattr(main_module, "discover_remote_projects", lambda: found)
    return remote


def _cli(remote: Remote, *argv: str) -> int:
    args = main_module.build_parser().parse_args([*argv])
    if argv[0] != "signature":
        args.workspace = str(remote.workspace)
    return args.func(args)


def _state(remote: Remote) -> tuple[str, str, str]:
    """Version, commit and folder contents of the installation: what must not change when an update is refused."""
    manifest = json.loads((remote.checkout / "eh3d.project.json").read_text(encoding="utf-8"))
    names = ",".join(sorted(path.name for path in remote.checkout.iterdir() if path.name != ".git"))
    return manifest["version"], git("rev-parse", "HEAD", cwd=remote.checkout), names


def _leftovers(remote: Remote) -> list[str]:
    return [path.name for path in remote.workspace.iterdir() if path.name.startswith(".") and (".update-" in path.name or ".clone-" in path.name)]


def _projects(remote: Remote) -> list[str]:
    """What the workspace holds apart from the own folder of the updater (lock and evidence)."""
    return [path.name for path in remote.workspace.iterdir() if path.name != ".eh3d-updater"]


def _sign_commits_with(remote: Remote, key: Path | None) -> None:
    git("config", "gpg.format", "ssh", cwd=remote.seed)
    git("config", "commit.gpgsign", "true" if key else "false", cwd=remote.seed)
    if key:
        git("config", "user.signingkey", str(key), cwd=remote.seed)


def _commit_signers(tmp_path: Path, key: Path) -> Path:
    """An allowed-signers file for commits: the principal is the e-mail of the committer."""
    signers = tmp_path / "commit_signers"
    signers.write_text("contract@example.invalid " + Path(f"{key}.pub").read_text(encoding="utf-8"), encoding="utf-8")
    return signers


def test_require_from_the_command_line_installs_updates_refuses_and_restores(world: Remote, tmp_path: Path, capsys) -> None:
    key, _ = _key(tmp_path, "mine")
    stranger, _ = _key(tmp_path, "stranger")
    assert _cli(world, "signature", "--set", "require") == 0
    settings.save_settings(allowed_signers_file=str(_commit_signers(tmp_path, key)))

    # the first commit of the remote is not signed: nothing is installed
    assert _cli(world, "install", NAME) == 1
    assert _projects(world) == []

    _sign_commits_with(world, key)
    world.push("1.1.0", "signed", {"notes.txt": "one\n"})
    assert _cli(world, "install", NAME) == 0, capsys.readouterr()
    world.push("1.2.0", "signed", {"notes.txt": "two\n"})
    assert _cli(world, "update", NAME) == 0, capsys.readouterr()
    in_use = _state(world)
    assert in_use[0] == "1.2.0"

    refused = [
        ("1.3.0", None, GOOD_BUILD),
        ("1.4.0", stranger, GOOD_BUILD),
        ("1.5.0", key, BROKEN_BUILD),
    ]
    for version, signer, build in refused:
        _sign_commits_with(world, signer)
        world.push(version, "candidate", build)
        capsys.readouterr()
        assert _cli(world, "update", NAME) == 1, version
        assert "FAIL" in capsys.readouterr().out, version
        assert _state(world) == in_use, version
        assert _leftovers(world) == [], version

    # the next good release is installed over the untouched one, and the one it replaced can be put back
    _sign_commits_with(world, key)
    world.push("1.6.0", "signed and fixed", GOOD_BUILD)
    assert _cli(world, "update", NAME) == 0, capsys.readouterr()
    assert _state(world)[0] == "1.6.0"
    assert _cli(world, "restore-backup", NAME) == 0, capsys.readouterr()
    assert _state(world)[:2] == in_use[:2]


def test_release_from_the_command_line_with_a_test_key_goes_only_from_release_to_release(world: Remote, tmp_path: Path, capsys) -> None:
    key, allowed = _key(tmp_path, "release")
    stranger, _ = _key(tmp_path, "stranger")
    assert _cli(world, "signature", "--set", "release") == 0
    settings.save_settings(release_signers_file=str(allowed))
    _tag(world.seed, "v1.0.0", key)
    assert _cli(world, "install", NAME) == 0, capsys.readouterr()
    world.push("1.1.0", "next", {"notes.txt": "one\n"})
    _tag(world.seed, "v1.1.0", key)
    assert _cli(world, "update", NAME) == 0, capsys.readouterr()
    in_use = _state(world)
    assert in_use[0] == "1.1.0"

    for version, signer, build in [("1.2.0", None, GOOD_BUILD), ("1.3.0", stranger, GOOD_BUILD), ("1.4.0", key, BROKEN_BUILD)]:
        world.push(version, "candidate", build)
        _tag(world.seed, f"v{version}", signer)
        assert _cli(world, "update", NAME) == 1, version
        assert _state(world) == in_use, version
        assert _leftovers(world) == [], version

    world.push("1.5.0", "fixed", GOOD_BUILD)
    _tag(world.seed, "v1.5.0", key)
    assert _cli(world, "update", NAME) == 0, capsys.readouterr()
    assert _state(world)[0] == "1.5.0"


def test_the_word_required_saved_by_hand_is_as_strict_as_require(world: Remote, capsys) -> None:
    settings.save_settings(signature_policy="required")
    assert _cli(world, "install", NAME) == 1
    assert _projects(world) == []
    assert "FAIL" in capsys.readouterr().out
