# =============================================================================
# EH3D-UPDATER - Start check and way back: rollback.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Whether a new version starts, and how the previous one is put back when it does not.

The start check runs a program only far enough to show that it loads (its version or its help), in a process of its own, with a time limit and with the
folders of the person pointed at an empty scratch folder. A release is checked before it is put in use, so one that does not start never replaces the
version in use. An update of a git checkout is checked after it was put in place, and a small journal says what is going on, so that an update that is cut
(power, a killed process) is finished or undone at the next run. Nothing is deleted: the version that failed is kept beside the installation.

Settings (`~/.eh3d_updater_settings.json`):

* `start_check`: `false` (or `"off"`) switches the start check off. `EH3D_UPDATER_START_CHECK` wins over it.
* `start_timeout_seconds`: how long a start, and a service that answered before an update, may take (60 by default). `EH3D_UPDATER_START_TIMEOUT` wins.
* `start_checks`: `{"EH3D-NAME": ["program", "argument", ...]}` replaces the built-in check of a project, or gives one to a project that has none.

Standard library only."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from .settings import load_settings

#: Seconds a start may take when `start_timeout_seconds` is not set.
DEFAULT_START_TIMEOUT = 60.0
#: Seconds the question "was the service answering before the update?" may take.
BEFORE_TIMEOUT = 3.0
_OFF = ("0", "false", "no", "off")

PHASE_PROMOTING = "promoting"   # the two renames are being made
PHASE_PROMOTED = "promoted"     # the new checkout is in place: only the checks are left
PHASE_RESTORING = "restoring"   # the previous installation is being put back

_JOURNAL_PREFIX = ".eh3d_updater_rollback-"

#: The programs that answer without opening a window or touching a machine, as their own command line reads them: (program, argument, the answer names the version).
#: The console programs of the drill and route tools print their first screen with `--dump` and end; in the scratch folder there is no machine set up.
BUILT_IN_CHECKS: dict[str, tuple[str, str, bool]] = {
    "EH3D-AUTOLEVEL": ("eh3d-autolevel", "--help", False),
    "EH3D-BUNGARD-GUI": ("bungard-gui", "--version", True),
    "EH3D-CAM-DEBUGGER": ("eh3d-camdebug", "--help", False),
    "EH3D-DRILLPRO": ("drillpro-console", "--dump", False),
    "EH3D-GERBERVIEWER": ("eh3d-gerberview", "--help", False),
    "EH3D-ISOCAM": ("eh3d-isocam", "--help", False),
    "EH3D-PHOENIX-3DP": ("phoenix-3dp", "--version", True),
    "EH3D-PHOENIX-CAD": ("eh3d-phoenix-cad", "--help", False),
    "EH3D-PHOENIX-CNC": ("phoenix-cnc", "--version", True),
    "EH3D-PHOENIX-LASER": ("phoenix-laser", "--help", False),
    "EH3D-PHOENIX-PCB": ("phoenix", "--help", False),
    "EH3D-PHOENIX-PNP": ("phoenix-pnp", "--help", False),
    "EH3D-ROUTEPRO": ("routepro-console", "--dump", False),
    "EH3D-SERVER": ("eh3d-server", "--version", True),
    "EH3D-STENCILCAM": ("eh3d-stencilcam", "--help", False),
    "EH3D-SUITE-LAUNCHER": ("eh3d-launcher", "--help", False),
    "EH3D-TOOL-MANAGER": ("eh3d-tools", "--help", False),
    "EH3D-VISION-STUDIO": ("eh3d-vision", "--help", False),
}


def enabled() -> bool:
    value = os.environ.get("EH3D_UPDATER_START_CHECK")
    if value is None or not value.strip():
        value = load_settings().get("start_check")
    return value is None or str(value).strip().lower() not in _OFF


def start_timeout() -> float:
    """The limit in seconds: the environment variable, else the setting, when it is a number above 0 and below an hour; else the default."""
    for value in (os.environ.get("EH3D_UPDATER_START_TIMEOUT"), load_settings().get("start_timeout_seconds")):
        if isinstance(value, bool) or value is None:
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if 0 < number < 3600:
            return number
    return DEFAULT_START_TIMEOUT


def configured_check(name: str) -> list[str] | None:
    """The command of the setting `start_checks` for `name`: a list of at least one text. Anything else is not a command."""
    table = load_settings().get("start_checks")
    command = table.get(name) if isinstance(table, dict) else None
    if isinstance(command, list) and command and all(isinstance(item, str) and item for item in command):
        return list(command)
    return None


def _isolated_environment(scratch: Path) -> dict[str, str]:
    """The environment of a start check: the program must not read or change what the person keeps."""
    environment = dict(os.environ)
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
        folder = scratch / key.lower()
        folder.mkdir(exist_ok=True)
        environment[key] = str(folder)
    return environment


def run_check(command: list[str], *, expect: str | None = None, timeout: float | None = None) -> str | None:
    """None when `command` ends with 0 in time (and, with `expect`, names it in what it writes); else why not. The whole tree of a command that hangs is stopped."""
    from .install import _run_limited

    limit = timeout or start_timeout()
    with tempfile.TemporaryDirectory(prefix="eh3d-start-", ignore_cleanup_errors=True) as folder:
        scratch = Path(folder)
        options: dict[str, object] = {"cwd": str(scratch), "env": _isolated_environment(scratch), "capture_output": True, "text": True, "errors": "replace",
                                      "stdin": subprocess.DEVNULL, "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
        try:
            result = _run_limited(command, options, limit)
        except subprocess.TimeoutExpired:
            return f"did not answer within {limit:g} seconds"
        except (OSError, ValueError) as error:
            return str(error)[:200]
    if result.returncode != 0:
        lines = (result.stderr or result.stdout or "").strip().splitlines()
        return f"ended with {result.returncode}" + (f": {lines[-1][:200]}" if lines else "")
    if expect and expect not in f"{result.stdout} {result.stderr}":
        return f"does not say it is version {expect}"
    return None


def find_program(folder: Path, program: str) -> Path | None:
    """The program in an unpacked release: in its folder or in the one folder each package unpacks to."""
    names = (f"{program}.exe",) if os.name == "nt" and not Path(program).suffix else (program,)
    for name in names:
        for pattern in (name, f"*/{name}"):
            found = sorted(path for path in folder.glob(pattern) if path.is_file())
            if found:
                return found[0]
    return None


@dataclass(frozen=True)
class ReleaseCheck:
    #: the program that was tried, or None when this release has no start check
    program: str | None
    #: why it does not start, or None
    problem: str | None = None


def check_release_folder(name: str, version: str, content: Path, previous: Path | None) -> ReleaseCheck:
    """Tries the unpacked release `content`. `previous` is the folder of the version in use: a program it has and the new one lacks is a failure."""
    if not enabled():
        return ReleaseCheck(None)
    command = configured_check(name)
    if command is not None:
        found = find_program(content, command[0])
        if found is None:
            return ReleaseCheck(command[0], "the program of the configured start check is not in the release")
        return ReleaseCheck(found.name, run_check([str(found), *command[1:]]))
    built_in = BUILT_IN_CHECKS.get(name)
    if built_in is None:
        return ReleaseCheck(None)
    program, argument, names_version = built_in
    found = find_program(content, program)
    if found is None:
        if previous is not None and find_program(previous, program) is not None:
            return ReleaseCheck(program, "the program is not in the new release")
        return ReleaseCheck(None)
    return ReleaseCheck(found.name, run_check([str(found), argument], expect=version if names_version else None))


def checkout_problem(name: str, path: Path) -> str | None:
    """The configured start check of a git checkout (there is no built-in one: what starts depends on how it was built). A program that is a path of the
    checkout is run from there, any other one is looked for in PATH."""
    command = configured_check(name)
    if command is None or not enabled():
        return None
    inside = path / command[0]
    if inside.is_file():
        command[0] = str(inside)
    return run_check(command)


# -- services ----------------------------------------------------------------

def answers(url: str, timeout: float = BEFORE_TIMEOUT) -> str | None:
    """None when `url` (a service of this computer) answers with a 2xx status; else why not."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as reply:
            return None if 200 <= reply.status < 300 else f"HTTP {reply.status}"
    except urllib.error.HTTPError as error:
        return f"HTTP {error.code}"
    except (OSError, ValueError) as error:
        return str(getattr(error, "reason", error))[:200]


def wait_for_service(url: str, limit: float | None = None) -> str | None:
    """None as soon as `url` answers; else the last reason, after `limit` seconds."""
    end = time.monotonic() + (limit or start_timeout())
    while True:
        reason = answers(url, max(min(end - time.monotonic(), 5.0), 0.2))
        if reason is None or time.monotonic() >= end:
            return reason
        time.sleep(0.2)


# -- the journal of an update of a checkout ------------------------------------

def write_json(path: Path, data: dict) -> None:
    """Written aside, forced to disk and moved into place, so a cut leaves the old file or the new one."""
    aside = path.with_name(path.name + ".new")
    with open(aside, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(data, indent=2) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(aside, path)


def journal_path(root: Path, name: str) -> Path:
    return root / f"{_JOURNAL_PREFIX}{name}.json"


def begin(root: Path, name: str, *, backup: str, health_url: str | None) -> None:
    write_json(journal_path(root, name), {"name": name, "backup": backup, "health_url": health_url, "phase": PHASE_PROMOTING})


def set_phase(root: Path, name: str, phase: str) -> None:
    data = read_journal(root, name)
    if data is not None:
        write_json(journal_path(root, name), {**data, "phase": phase})


def read_journal(root: Path, name: str) -> dict | None:
    try:
        data = json.loads(journal_path(root, name).read_text(encoding="utf-8"))
        url = data["health_url"]
        plain = isinstance(data["backup"], str) and Path(data["backup"]).name == data["backup"] and data["backup"].startswith(f"{name}.backup-")
        if data["name"] != name or not plain or data["phase"] not in (PHASE_PROMOTING, PHASE_PROMOTED, PHASE_RESTORING):
            return None
        if url is not None and not (isinstance(url, str) and url.startswith("http://127.0.0.1:")):
            return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return data


def end(root: Path, name: str) -> None:
    journal_path(root, name).unlink(missing_ok=True)


def put_back(root: Path, name: str) -> Path | None:
    """Puts the previous installation back and keeps the failed one; returns where the failed one is. It can be cut at any step and run again."""
    data = read_journal(root, name)
    if data is None:
        return None
    path, backup = root / name, root / data["backup"]
    if not backup.is_dir():
        end(root, name)
        return None
    set_phase(root, name, PHASE_RESTORING)
    failed = None
    if path.exists():
        failed = root / f"{name}.failed-{uuid4().hex[:8]}"
        path.rename(failed)
    backup.rename(path)
    end(root, name)
    return failed


def recover(root: Path) -> list[str]:
    """Finishes or undoes every update of a checkout that an earlier run did not finish. Returns what was done, one line each."""
    done: list[str] = []
    for journal in sorted(root.glob(f"{_JOURNAL_PREFIX}*.json")):
        name = journal.name[len(_JOURNAL_PREFIX):-len(".json")]
        data = read_journal(root, name)
        if data is None:
            done.append(f"{name}: {journal.name} cannot be read and was left as it is")
            continue
        path, backup = root / name, root / data["backup"]
        try:
            if data["phase"] == PHASE_RESTORING:
                if backup.is_dir():
                    put_back(root, name)
                    done.append(f"{name}: restored the previous installation")
                end(root, name)
            elif not path.exists():
                if backup.is_dir():
                    backup.rename(path)
                    done.append(f"{name}: restored the previous installation")
                end(root, name)
            elif not backup.is_dir():
                end(root, name)
            else:
                problem = checkout_problem(name, path)
                silent: str | None = None
                if problem is None and data["health_url"]:
                    answer = wait_for_service(data["health_url"])
                    # a service that answers with an error is a failure; one that does not answer may just not have been started since the cut
                    if answer is not None and answer.startswith("HTTP "):
                        problem = answer
                    else:
                        silent = answer
                if problem is None:
                    end(root, name)
                    if silent is None:
                        done.append(f"{name}: the interrupted update starts and was kept")
                    else:
                        done.append(f"{name}: the interrupted update was kept, but its service does not answer at {data['health_url']} ({silent}) and could not be "
                                    f"checked: start it, and use `restore-backup {name}` if it does not work")
                else:
                    failed = put_back(root, name)
                    done.append(f"{name}: restored the previous installation ({problem}); the failed one is in {failed}")
        except OSError as error:
            done.append(f"{name}: the interrupted update could not be undone ({error}); the previous installation is {backup}")
    return done
