# =============================================================================
# EH3D-UPDATER - tests/test_release_tags.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The default signature policy, `release`, against real git repositories and a real SSH key: the candidate is the newest release tag
signed with the release key and never the tip of the branch; an unsigned, lightweight or foreign-signed tag, a tag whose manifest holds
another version and a repository with no tag are refused before anything is built; the source of the repositories can be a mirror."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from eh3d_updater import install, registry, settings, signature
from eh3d_updater.install import clone_or_pull
from eh3d_updater.signature import SignaturePolicy, current_policy, release_candidate
from repo_helpers import entry, git, make_remote

needs_ssh_keygen = pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="ssh-keygen not available")


def _key(tmp_path: Path, name: str) -> tuple[Path, Path]:
    key = tmp_path / name
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True, timeout=60)
    allowed = tmp_path / f"{name}.allowed"
    allowed.write_text("eh3d-release " + (tmp_path / f"{name}.pub").read_text(encoding="utf-8"), encoding="utf-8")
    return key, allowed


def _tag(seed: Path, tag: str, key: Path | None) -> None:
    """A tag on the tip of the seed, signed with `key` (an annotated tag without a signature when None), pushed to the remote."""
    if key is None:
        git("tag", "-a", tag, "-m", tag, cwd=seed)
    else:
        git("-c", "gpg.format=ssh", "-c", f"user.signingkey={key}", "tag", "-s", tag, "-m", tag, cwd=seed)
    git("push", "origin", tag, cwd=seed)


@pytest.fixture
def release_mode(monkeypatch):
    """The default policy, as a person who never touched the setting has it."""
    monkeypatch.delenv("EH3D_UPDATER_REQUIRE_SIGNED", raising=False)


def _use_signers(allowed: Path) -> None:
    settings.save_settings(release_signers_file=str(allowed))


def test_nothing_chosen_means_only_signed_releases(release_mode):
    policy = current_policy()
    assert policy.mode == "release" and policy.required and policy.release_tags
    assert policy.release_signers_file is None


def test_the_environment_can_choose_release_and_a_saved_file_of_signers_is_read(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("EH3D_UPDATER_REQUIRE_SIGNED", "release")
    settings.save_settings(release_signers_file=str(tmp_path / "keys"))
    policy = current_policy()
    assert policy.mode == "release" and policy.release_signers_file == str(tmp_path / "keys")


def test_the_built_in_key_is_the_published_release_key():
    assert signature.RELEASE_ALLOWED_SIGNERS.startswith("eh3d-release ssh-ed25519 ")
    assert signature.RELEASE_ALLOWED_SIGNERS.endswith("\n")


def test_a_repository_without_a_release_tag_is_not_installed(tmp_path: Path, monkeypatch, release_mode):
    remote = make_remote(tmp_path, clone=False)
    monkeypatch.setattr(install, "github_repo_url", lambda _entry: str(remote.bare))
    result = clone_or_pull(entry(), remote.workspace, verify_build=False)
    assert not result.ok and "no release tag" in result.message
    assert list(remote.workspace.iterdir()) == []


def test_an_annotated_tag_without_a_signature_is_refused(tmp_path: Path, monkeypatch, release_mode):
    remote = make_remote(tmp_path, clone=False)
    _tag(remote.seed, "v1.0.0", None)
    monkeypatch.setattr(install, "github_repo_url", lambda _entry: str(remote.bare))
    result = clone_or_pull(entry(), remote.workspace, verify_build=False)
    assert not result.ok and "v1.0.0" in result.message and "SSH signature" in result.message
    assert list(remote.workspace.iterdir()) == []


def test_a_lightweight_tag_is_refused(tmp_path: Path):
    remote = make_remote(tmp_path)
    git("tag", "v1.0.0", cwd=remote.checkout)
    git("push", "origin", "v1.0.0", cwd=remote.checkout)
    found = release_candidate(remote.checkout, SignaturePolicy(True, release_tags=True))
    assert isinstance(found, str) and "lightweight" in found


@needs_ssh_keygen
def test_a_tag_signed_with_another_key_is_refused(tmp_path: Path, monkeypatch, release_mode):
    _right, allowed = _key(tmp_path, "release")
    wrong, _ = _key(tmp_path, "stranger")
    remote = make_remote(tmp_path, clone=False)
    _tag(remote.seed, "v1.0.0", wrong)
    _use_signers(allowed)
    monkeypatch.setattr(install, "github_repo_url", lambda _entry: str(remote.bare))
    result = clone_or_pull(entry(), remote.workspace, verify_build=False)
    assert not result.ok and "not signed with the release key" in result.message
    assert list(remote.workspace.iterdir()) == []


@needs_ssh_keygen
def test_the_built_in_key_refuses_a_tag_signed_with_any_other_key(tmp_path: Path):
    other, _ = _key(tmp_path, "other")
    remote = make_remote(tmp_path)
    git("-c", "gpg.format=ssh", "-c", f"user.signingkey={other}", "tag", "-s", "v1.0.0", "-m", "v1.0.0", cwd=remote.checkout)
    git("push", "origin", "v1.0.0", cwd=remote.checkout)
    found = release_candidate(remote.checkout, SignaturePolicy(True, release_tags=True))
    assert isinstance(found, str) and "v1.0.0" in found


@needs_ssh_keygen
def test_a_signed_release_is_installed_at_its_tag_and_not_at_the_tip_of_the_branch(tmp_path: Path, monkeypatch, release_mode):
    key, allowed = _key(tmp_path, "release")
    remote = make_remote(tmp_path, clone=False)
    tagged = git("rev-parse", "HEAD", cwd=remote.seed)
    _tag(remote.seed, "v1.0.0", key)
    # a commit after the release, not signed and not released: it must not be what is installed
    remote.push("1.1.0", "not released", {"docs/later.txt": "later\n"})
    _use_signers(allowed)
    monkeypatch.setattr(install, "github_repo_url", lambda _entry: str(remote.bare))
    result = clone_or_pull(entry(), remote.workspace, verify_build=False)
    assert result.ok, result.message
    assert git("rev-parse", "HEAD", cwd=remote.checkout) == tagged
    assert not (remote.checkout / "docs" / "later.txt").exists()


@needs_ssh_keygen
def test_a_tag_whose_manifest_holds_another_version_is_refused(tmp_path: Path, monkeypatch, release_mode):
    key, allowed = _key(tmp_path, "release")
    remote = make_remote(tmp_path, "1.0.0", clone=False)
    _tag(remote.seed, "v2.0.0", key)
    _use_signers(allowed)
    monkeypatch.setattr(install, "github_repo_url", lambda _entry: str(remote.bare))
    result = clone_or_pull(entry(), remote.workspace, verify_build=False)
    assert not result.ok and "v2.0.0" in result.message and "1.0.0" in result.message
    assert list(remote.workspace.iterdir()) == []


@needs_ssh_keygen
def test_an_update_goes_to_the_newest_signed_release_and_refuses_a_newer_unsigned_one(tmp_path: Path, monkeypatch, release_mode):
    key, allowed = _key(tmp_path, "release")
    remote = make_remote(tmp_path, clone=False)
    _tag(remote.seed, "v1.0.0", key)
    _use_signers(allowed)
    monkeypatch.setattr(install, "github_repo_url", lambda _entry: str(remote.bare))
    assert clone_or_pull(entry(), remote.workspace, verify_build=False).ok
    # a signed 1.1.0 and, after it, a commit on the branch that nobody released
    released = remote.push("1.1.0", "second release", {"docs/second.txt": "two\n"})
    _tag(remote.seed, "v1.1.0", key)
    remote.push("1.2.0", "not released", {"docs/third.txt": "three\n"})
    result = clone_or_pull(entry(), remote.workspace, verify_build=False)
    assert result.ok, result.message
    assert git("rev-parse", "HEAD", cwd=remote.checkout) == released
    # a newer tag that is not signed stops the update; the installed release stays
    _tag(remote.seed, "v1.2.0", None)
    result = clone_or_pull(entry(), remote.workspace, verify_build=False)
    assert not result.ok and "v1.2.0" in result.message
    assert git("rev-parse", "HEAD", cwd=remote.checkout) == released


@needs_ssh_keygen
def test_a_checkout_newer_than_the_newest_signed_release_is_kept_until_the_next_one(tmp_path: Path, monkeypatch, release_mode):
    key, allowed = _key(tmp_path, "release")
    remote = make_remote(tmp_path, clone=False)
    _tag(remote.seed, "v1.0.0", key)
    # installed from the branch before the releases were signed: a commit after the tag
    tip = remote.push("1.1.0", "installed from the branch", {"docs/tip.txt": "tip\n"})
    git("clone", str(remote.bare), str(remote.checkout), cwd=tmp_path)
    _use_signers(allowed)
    monkeypatch.setattr(install, "github_repo_url", lambda _entry: str(remote.bare))
    # the release would be a step back: nothing changes, it is not an error and the message names the release it waits after
    result = clone_or_pull(entry(), remote.workspace, verify_build=False)
    assert result.ok, result.message
    assert "ahead_of_release" in repr(result.message) or "v1.0.0" in str(result.message)
    assert git("rev-parse", "HEAD", cwd=remote.checkout) == tip
    # the next signed release, after the installed commit, is installed as usual
    released = remote.push("1.2.0", "next release", {"docs/next.txt": "next\n"})
    _tag(remote.seed, "v1.2.0", key)
    result = clone_or_pull(entry(), remote.workspace, verify_build=False)
    assert result.ok, result.message
    assert git("rev-parse", "HEAD", cwd=remote.checkout) == released


def test_the_warn_mode_still_installs_the_tip_of_the_branch(tmp_path: Path, monkeypatch):
    # the fixture of every test sets EH3D_UPDATER_REQUIRE_SIGNED=0: the warn mode
    remote = make_remote(tmp_path, clone=False)
    tip = remote.push("1.1.0", "tip", {"docs/tip.txt": "tip\n"})
    monkeypatch.setattr(install, "github_repo_url", lambda _entry: str(remote.bare))
    result = clone_or_pull(entry(), remote.workspace, verify_build=False)
    assert result.ok, result.message
    assert git("rev-parse", "HEAD", cwd=remote.checkout) == tip


# ---- the source of the repositories ----

def test_the_source_is_github_by_default(monkeypatch):
    monkeypatch.delenv("EH3D_UPDATER_SOURCE_BASE", raising=False)
    assert registry.source_base() == "https://github.com/JuanenRac"
    assert registry.github_repo_url(entry()) == "https://github.com/JuanenRac/EH3D-EXAMPLE"


def test_a_mirror_from_the_settings_or_the_environment_is_used(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("EH3D_UPDATER_SOURCE_BASE", raising=False)
    settings.save_settings(source_base_url="https://git.example.org/eh3d/")
    assert registry.github_repo_url(entry()) == "https://git.example.org/eh3d/EH3D-EXAMPLE"
    monkeypatch.setenv("EH3D_UPDATER_SOURCE_BASE", str(tmp_path))
    assert registry.github_repo_url(entry()) == f"{tmp_path}/EH3D-EXAMPLE"
    # the pages of GitHub stay on GitHub
    assert registry.github_issues_url(entry()) == "https://github.com/JuanenRac/EH3D-EXAMPLE/issues"


def test_a_source_that_is_not_https_or_a_folder_is_not_used(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("EH3D_UPDATER_SOURCE_BASE", raising=False)
    for bad in ("http://plain.example.org/x", "ftp://x", "https://", str(tmp_path / "missing"), 7, ["https://x"]):
        settings.SETTINGS_PATH.write_text(json.dumps({"source_base_url": bad}), encoding="utf-8")
        assert registry.source_base() == "https://github.com/JuanenRac", bad


def test_a_folder_mirror_installs_like_the_remote(tmp_path: Path, monkeypatch):
    # warn mode (the fixture); the mirror is a folder that holds the repository under the name of the project
    remote = make_remote(tmp_path, clone=False)
    mirror = tmp_path / "mirror"
    mirror.mkdir()
    git("clone", "--bare", str(remote.bare), str(mirror / "EH3D-EXAMPLE"), cwd=tmp_path)
    monkeypatch.setenv("EH3D_UPDATER_SOURCE_BASE", str(mirror))
    result = clone_or_pull(entry(), remote.workspace, verify_build=False)
    assert result.ok, result.message
