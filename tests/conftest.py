# =============================================================================
# EH3D-UPDATER - tests/conftest.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Every test runs with the commit-signature policy explicitly OFF unless it
turns it on itself, so a developer whose own ~/.eh3d_updater_settings.json
requires signed commits does not see unrelated tests fail on unsigned test
repositories. git also runs without the machine's global/system config, so
a developer's own commit-signing or hook settings cannot change what the
tests see."""
import os
import shutil

import pytest

from eh3d_updater import github_client, settings


def pytest_sessionstart(session):   # noqa: ANN001, ARG001 - the hook of pytest
    """Without ssh-keygen the tests of the signed releases skip. On the CI that would pass without having checked them, so it stops there."""
    if os.environ.get("GITHUB_ACTIONS") == "true" and shutil.which("ssh-keygen") is None:
        pytest.exit("ssh-keygen is missing: the tests of the signed releases would all be skipped", returncode=1)


@pytest.fixture(autouse=True)
def _signature_policy_off(monkeypatch, tmp_path_factory):
    monkeypatch.setenv("EH3D_UPDATER_REQUIRE_SIGNED", "0")
    # the tests of the git checkouts say so; the tests of the folder of releases set their own source
    monkeypatch.setenv("EH3D_UPDATER_UPDATE_SOURCE", "github")
    # no test has a person to answer the question before an install or update: those of the question remove it
    monkeypatch.setenv("EH3D_UPDATER_ASSUME_YES", "1")
    for name in ("EH3D_UPDATER_PACKAGES_ROOT", "EH3D_UPDATER_PACKAGES_DIR", "EH3D_UPDATER_PACKAGES_ARCH", "EH3D_UPDATER_SOURCE_BASE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("EH3D_UPDATER_ALLOWED_SIGNERS", raising=False)
    monkeypatch.delenv("EH3D_UPDATER_EXPECTED_FINGERPRINT", raising=False)
    empty = tmp_path_factory.mktemp("gitconfig") / "config"
    empty.write_text("", encoding="utf-8")
    monkeypatch.setenv("EH3D_UPDATER_LOG_DIR", str(tmp_path_factory.mktemp("logs")))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    # Preferences and the cached repository listing live in the home folder:
    # each test gets its own, so nothing is read from or written to the real one.
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setattr(settings, "SETTINGS_PATH", home / ".eh3d_updater_settings.json")
    monkeypatch.setattr(settings, "_LEGACY_LANG_PATH", home / ".eh3d_updater_lang.json")
    monkeypatch.setattr(github_client, "REPO_LIST_CACHE_PATH", home / ".eh3d_updater_repo_cache.json")
    # the test repositories live in a temporary folder, not on GitHub: the check of the origin is off unless a test turns it on
    settings.save_settings(allow_foreign_origin=True)
