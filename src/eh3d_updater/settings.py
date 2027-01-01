# =============================================================================
# EH3D-UPDATER - Persisted user settings: settings.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Real, local persistence for the small set of choices this GUI should
remember across launches - real user request: the workspace root chosen
via "Browse" used to reset to `default_workspace_root()` (this repo's
own parent directory) on every single launch, with no way to keep a
different one. One JSON file in the user's own home directory, the same
real, simple mechanism `i18n.py`'s own language preference already used
(`~/.eh3d_updater_lang.json`) - this module supersedes that file
with a single shared one holding every remembered preference, migrating
a pre-existing language-only file forward the first time it runs so an
already-configured language is never silently lost.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .common_gate import parse_mode as _parse_mode

#: One JSON file in the user's own home directory - holds every real,
#: remembered preference (`lang`, `workspace_root`, ...) as a single flat
#: object, read-modify-write on every save so setting one key never
#: clobbers another.
SETTINGS_PATH = Path.home() / ".eh3d_updater_settings.json"

#: The old, language-only settings file `i18n.py` used before this
#: module existed - read once, as a migration source, if `SETTINGS_PATH`
#: itself has no `lang` key yet. Never written to again.
_LEGACY_LANG_PATH = Path.home() / ".eh3d_updater_lang.json"


def load_settings() -> dict[str, Any]:
    """Every real, currently-saved preference. Returns `{}` on a missing
    file, unreadable JSON, or a non-object top level - never raises, same
    "a saved preference is a nice-to-have, not a hard dependency" spirit
    as `i18n.py`'s own original try/except."""
    try:
        raw = SETTINGS_PATH.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, ValueError):  # ValueError covers bad JSON and bytes that are not UTF-8
        return {}
    return data if isinstance(data, dict) else {}


def _set_aside_unreadable() -> bool:
    """Before writing over a settings file whose content does not read, keeps it under another name: saving one value must not erase all the others.
    False when the file is there and could not be read or moved, so nothing should be written over it."""
    try:
        raw = SETTINGS_PATH.read_bytes()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    try:
        if isinstance(json.loads(raw.decode("utf-8")), dict):
            return True
    except ValueError:
        pass
    try:
        os.replace(SETTINGS_PATH, SETTINGS_PATH.with_name(SETTINGS_PATH.name + ".unreadable"))
    except OSError:
        return False
    return True


def save_settings(**updates: Any) -> bool:
    """Merges `updates` into whatever is already saved and writes the
    real, combined result back. Never raises (a read-only home directory or a
    permissions issue must never crash the GUI over a saved preference), and
    says whether it was saved, so a command can report a failure.
    """
    if not _set_aside_unreadable():
        return False
    current = load_settings()
    current.update(updates)
    # Written to a sibling file and swapped in, so a cut during the write
    # can never leave the saved preferences truncated.
    temporary = SETTINGS_PATH.with_name(SETTINGS_PATH.name + ".tmp")
    try:
        temporary.write_text(json.dumps(current, indent=2), encoding="utf-8")
        os.replace(temporary, SETTINGS_PATH)
    except OSError:
        try:
            temporary.unlink()
        except OSError:
            pass
        return False
    return True


#: How long a git command and a build/test script may run before the update gives up on it, in seconds (settings `git_timeout_s` and
#: `build_timeout_s` in the settings file; 0 means no limit).
DEFAULT_TIMEOUTS = {"git_timeout_s": 600, "build_timeout_s": 1800}


def get_timeout(key: str) -> float | None:
    """The limit in seconds for `key` (`git_timeout_s` or `build_timeout_s`): the saved value when it is a number from 0 to 86400, else the default. `None` means no limit."""
    value = load_settings().get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 86400:
        value = DEFAULT_TIMEOUTS[key]
    return float(value) or None


def get_saved_workspace_root() -> Path | None:
    """The real, previously chosen workspace root, only when it is still
    a real, existing directory on this machine - a saved path pointing
    at a since-deleted/renamed/unmounted location must never be silently
    handed to the rest of this tool as if it were still valid, which
    would make every real project inside it look "not installed"."""
    raw = load_settings().get("workspace_root")
    if not isinstance(raw, str) or not raw:
        return None
    path = Path(raw)
    return path if path.is_dir() else None


def save_workspace_root(path: Path) -> bool:
    return save_settings(workspace_root=str(path))


def get_saved_lang() -> str | None:
    """Real migration path: prefers the new shared settings file, and
    falls back to the legacy language-only file (never written again
    once this module exists) so an already-configured language survives
    the switch to this shared file instead of silently resetting to the
    OS locale/English on the next launch."""
    lang = load_settings().get("lang")
    if isinstance(lang, str) and lang:
        return lang
    try:
        raw = _LEGACY_LANG_PATH.read_text(encoding="utf-8")
        data = json.loads(raw)
        legacy_lang = data.get("lang") if isinstance(data, dict) else None
    except (OSError, ValueError, AttributeError):
        return None
    return legacy_lang if isinstance(legacy_lang, str) and legacy_lang else None


def save_lang(lang: str) -> None:
    save_settings(lang=lang)

def min_common_mode() -> str:
    """`warn` (the default) or `off`: whether a project that asks for a newer shared contracts repository than the installed one is told.

    The environment variable `EH3D_UPDATER_MIN_COMMON` wins over the saved setting `min_common_check`; anything else is the default. It never holds an update back."""
    return _parse_mode(os.environ.get("EH3D_UPDATER_MIN_COMMON") or load_settings().get("min_common_check"))


def require_version_bump() -> bool:
    """Whether an update that changes the commit but keeps the version number is refused (default: off).

    The environment variable `EH3D_UPDATER_REQUIRE_VERSION_BUMP` (1/true/yes/on or 0/false/no/off) wins over the saved setting `require_version_bump`; anything else is the default, so the check stays off until someone turns it on."""
    raw = os.environ.get("EH3D_UPDATER_REQUIRE_VERSION_BUMP")
    if raw is None or not raw.strip():
        raw = load_settings().get("require_version_bump")
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    return False
