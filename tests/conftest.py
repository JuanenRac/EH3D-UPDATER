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
import importlib.abc
import sys
from pathlib import Path

import pytest


class _OnlyTheSiblingSdk(importlib.abc.MetaPathFinder):
    """The optional hydra-umc-sdk is only the one of the checkout next to this repository, which a test puts on the path itself. A copy installed in the
    Python of this computer, perhaps an old one, must not change what the tests see: without this it turned the durable journal on in every test."""

    def find_spec(self, fullname, path=None, target=None):   # noqa: ANN001, ANN201 - the protocol of importlib
        if fullname == "hydra_umc_sdk" and not any(Path(entry).as_posix().endswith("HYDRA-UMC-SDK/clients/python/src") for entry in sys.path):
            raise ModuleNotFoundError("hydra_umc_sdk is hidden from the tests unless the sibling checkout is on the path", name=fullname)
        return None


for _name in [name for name in sys.modules if name.split(".")[0] == "hydra_umc_sdk"]:
    del sys.modules[_name]
sys.meta_path.insert(0, _OnlyTheSiblingSdk())

from eh3d_updater import github_client, settings  # noqa: E402


@pytest.fixture(autouse=True)
def _signature_policy_off(monkeypatch, tmp_path_factory):
    monkeypatch.setenv("EH3D_UPDATER_REQUIRE_SIGNED", "0")
    # the tests of the git checkouts say so; the tests of the folder of releases set their own source
    monkeypatch.setenv("EH3D_UPDATER_UPDATE_SOURCE", "github")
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
