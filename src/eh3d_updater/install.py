# =============================================================================
# EH3D-UPDATER - Clone/pull + delegate to each project's own build
# script: install.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
#
# Deliberately does NOT reimplement per-stack build logic (npm/cargo/go/
# gradlew/flutter/pip, 7 different toolchains across the ecosystem). Every
# project carries the common non-versioning build-test.sh/.bat entry point.
# It delegates to its own stack-aware check without incrementing a manifest or
# CHANGELOG, so fleet maintenance cannot manufacture a release merely by
# refreshing a checkout. Versioned build scripts remain an explicit human
# release action and are never selected here. The shared build-test entry point
# already knows its own real
# dependencies, venv/toolchain setup, and quirks (HYDRA-UMC-TELEMETRY-
# COLLECTOR/HYDRA-UMC-TOOL-CLI's module root being src/, not the repo
# root, for instance). Reimplementing that here would mean two places that
# both claim to know how to build a given project, guaranteed to drift.
# This module's own job ends at "clone/pull the source, then run whichever
# build script this specific checkout actually has."
# =============================================================================
from __future__ import annotations

import re
import stat
import sys
import subprocess
import os
import time
from contextlib import contextmanager
from shutil import Error as ShutilError, copy2, copytree, disk_usage, rmtree
from dataclasses import dataclass, field
from filecmp import cmp as same_content
from pathlib import Path
from typing import Callable, Iterator, Mapping
from uuid import uuid4

from . import rollback
from .dependencies import DependencyError, install_order
from .evidence import installed_state, record_attempt
from .messages import coded
from .project_manifest import ManifestValidationError, ProjectManifest, parse_manifest
from .registry import ProjectEntry, github_repo_url
from .signature import current_policy, moved_release_tag, release_candidate, unsigned_reason, verify_revision

def _health_check_url_for(entry: ProjectEntry) -> str | None:
    """The service a project declares (`service_port` and `service_health_path`, both), always on 127.0.0.1: what listens on this computer."""
    if entry.service_port is None or not entry.service_health_path:
        return None
    return f"http://127.0.0.1:{entry.service_port}{entry.service_health_path}"


def recover_interrupted_promotions(workspace_root: Path) -> list[str]:
    """Finishes or undoes an update that an earlier run did not finish (a killed process, a power cut between the two renames or before the checks).
    Called before every install, update, restore and clean-up. Returns what was done."""
    done = rollback.recover(workspace_root)
    for line in done:
        print(line, file=sys.stderr)
    return done


# Checked in this order - the first one that exists in the checkout is the
# one actually run. Covers every real name used across the 44 projects
# (see this module's own header comment) without needing a per-project
# override in registry.py for something this mechanical.
BUILD_TEST_SCRIPT_POSIX = "build-test.sh"
BUILD_TEST_SCRIPT_WINDOWS = "build-test.bat"
# A repository without a build-test script is checked with its test script (it does not change versions).
FALLBACK_TEST_SCRIPT_POSIX = "test.sh"
FALLBACK_TEST_SCRIPT_WINDOWS = "test.bat"

# The GUI consumes these events to show the same real work that the CLI does.
# A callback is deliberately optional: command-line users retain normal child
# process output, while the GUI captures it so Windows never needs a second
# terminal window merely to show a project's build output.
ProgressCallback = Callable[[str, str], None]


#: Exit code of a build-test that could not validate because a tool it needs is not installed (the BSD EX_TEMPFAIL value). It means
#: "validation unavailable", which is not the same as "validation failed": a repository that wants this state uses it, and the person decides.
BUILD_TEST_UNAVAILABLE_EXIT = 75


@dataclass
class InstallResult:
    ok: bool
    message: str
    output: str = ""
    #: True when a build-test reported that it could not validate (see BUILD_TEST_UNAVAILABLE_EXIT), as opposed to having failed.
    unavailable: bool = False
    #: Things the person has to know about a good result (files that stayed in the previous installation, for one).
    notes: list[str] = field(default_factory=list)


def _stop_tree(process: subprocess.Popen) -> None:
    """Ends the process this module started and everything it started (a build script leaves children behind that a plain kill would not reach)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, check=False, creationflags=subprocess.CREATE_NO_WINDOW, timeout=60)
    else:
        import signal

        try:
            os.killpg(process.pid, signal.SIGKILL)
        except OSError:
            process.kill()


def _timeout_for(cmd: list[str]) -> float | None:
    """How long a git command or a build/test script may run (settings `git_timeout_s` and `build_timeout_s`; 0 means no limit)."""
    from .settings import get_timeout

    return get_timeout("git_timeout_s" if cmd and Path(cmd[0]).stem.lower() == "git" else "build_timeout_s")


def _run(
    cmd: list[str], cwd: Path, *, capture_output: bool = False, timeout: float | None = None
) -> subprocess.CompletedProcess[str]:
    kwargs: dict[str, object] = {"cwd": str(cwd), "check": False}
    if capture_output:
        kwargs.update({"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace"})
    # A git that wants a password must fail at once instead of waiting for a person who is not at the keyboard.
    kwargs["env"] = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    if not cmd or Path(cmd[0]).stem.lower() != "git":
        # a script of a project that is being built has no use for the person's GitHub token
        for name in [name for name in kwargs["env"] if name.upper() in ("GITHUB_TOKEN", "GH_TOKEN")]:
            del kwargs["env"][name]
    # The GUI is started with pythonw on Windows. Do not let git or a child
    # build script create a surprise console while its output is captured for
    # the in-window checkpoint log.
    if capture_output and os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        # Ecosystem .bat files deliberately finish with `pause` when an
        # operator double-clicks them.  In the GUI they run as a child with
        # captured evidence instead, so provide one harmless newline and do
        # not leave a hidden child waiting forever for a keypress.
        kwargs["input"] = "\n"
    limit = _timeout_for(cmd) if timeout is None else (timeout or None)
    try:
        return _run_limited(cmd, kwargs, limit)
    except FileNotFoundError as exc:
        raise InstallError(coded("tool_missing", tool=cmd[0], error=str(exc))) from exc
    except subprocess.TimeoutExpired as exc:
        raise InstallError(coded("timed_out", tool=cmd[0], seconds=int(exc.timeout))) from exc


def _run_limited(cmd: list[str], kwargs: dict[str, object], limit: float | None) -> subprocess.CompletedProcess[str]:
    """`subprocess.run` that, when the time runs out, stops the whole tree of the command and not only its first process."""
    if limit is None:
        return subprocess.run(cmd, timeout=limit, **kwargs)  # type: ignore[arg-type]
    options = dict(kwargs)
    options.pop("check", None)
    capture = bool(options.pop("capture_output", False))
    feed = options.pop("input", None)
    if capture:
        options["stdout"] = options["stderr"] = subprocess.PIPE
    if feed is not None:
        options["stdin"] = subprocess.PIPE
    if os.name == "nt":
        options["creationflags"] = int(options.get("creationflags", 0)) | subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[call-overload]
    else:
        options["start_new_session"] = True
    with subprocess.Popen(cmd, **options) as process:  # type: ignore[call-overload]
        try:
            out, err = process.communicate(feed, timeout=limit)
        except subprocess.TimeoutExpired:
            _stop_tree(process)
            process.communicate()
            raise
        except BaseException:
            _stop_tree(process)
            process.communicate()
            raise
        return subprocess.CompletedProcess(cmd, process.returncode, out, err)


def _rmtree_best_effort(path: Path) -> None:
    """Removes a staging directory this module created and no longer
    needs, tolerating a Windows-specific rough edge: a child process (git,
    or a project's own build-test.sh/.bat) can leave a file handle open
    for a brief moment even after that process has already exited,
    turning an immediate rmtree into a spurious PermissionError. Retries
    a few times with a short pause instead of either raising (this is
    always best-effort cleanup of OUR OWN temporary directory, never
    something that should fail the caller's own real result) or silently
    giving up on the very first attempt."""
    def _writable_and_again(function, target, *_error):
        # git writes its pack files read-only: on Windows deleting them fails until the flag is cleared, and a refused or failed candidate was left behind as a directory
        try:
            os.chmod(target, stat.S_IWRITE | stat.S_IREAD)
            function(target)
        except OSError:
            pass

    for attempt in range(5):
        try:
            if sys.version_info >= (3, 12):
                rmtree(path, onexc=_writable_and_again)
            else:
                rmtree(path, onerror=_writable_and_again)
            if not path.exists():
                return
            raise OSError(f"{path} could not be removed")
        except FileNotFoundError:
            return
        except OSError:
            if attempt == 4:
                return
            time.sleep(0.2)


def _checkpoint(progress: ProgressCallback | None, phase: str, code: str, **params: object) -> None:
    if progress is not None:
        progress(phase, coded(code, **params))


def _normalized_remote(url: str) -> str:
    """A remote URL in one comparable shape: `git@github.com:owner/repo.git`, `ssh://git@github.com/owner/repo/` and `https://github.com/owner/repo` are the same repository."""
    text = url.strip()
    if text.startswith("git@") and ":" in text and "://" not in text:
        text = "https://" + text[4:].replace(":", "/", 1)
    if "://" in text:
        scheme, rest = text.split("://", 1)
        rest = rest.split("@", 1)[-1] if "@" in rest.split("/", 1)[0] else rest
        text = ("https" if scheme in ("ssh", "git", "http", "https") else scheme) + "://" + rest
    text = text.rstrip("/")
    if text.lower().endswith(".git"):
        text = text[:-4]
    return text.lower()


def _foreign_origin(path: Path, entry: ProjectEntry):   # noqa: ANN202 - CodedText | None
    """None when the `origin` of the checkout is the official repository of the project, otherwise the refusal: an update fetches from `origin` and then builds and runs
    what it brings, so a checkout whose `origin` is a fork or any other address is not updated. The setting `allow_foreign_origin` (default false) switches the check off."""
    from .settings import load_settings

    if load_settings().get("allow_foreign_origin") is True:
        return None
    try:
        result = subprocess.run(["git", "remote", "get-url", "origin"], cwd=str(path), check=False, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    actual = result.stdout.strip() if result.returncode == 0 else ""
    official = github_repo_url(entry)
    if actual and _normalized_remote(actual) != _normalized_remote(official):
        return coded("foreign_origin", path=str(path), origin=actual, official=official)
    return None


def _warn_if_policy_invalid(progress: ProgressCallback | None, policy) -> None:   # noqa: ANN001 - SignaturePolicy
    """A signature setting the updater does not recognise is treated as "require"; the steps say which value it was."""
    if policy.invalid:
        _checkpoint(progress, "validation", "cp_policy_invalid", setting=policy.invalid)


def _release_or_refusal(progress: ProgressCallback | None, repo: Path, policy):   # noqa: ANN001, ANN202 - SignaturePolicy -> tuple | str | None
    """In the release mode, the newest release tag of `repo` and its commit when the tag is signed with the release key, or the reason it is refused; None in the
    other modes (the tip of the branch is the candidate there)."""
    if not policy.release_tags:
        return None
    found = release_candidate(repo, policy)
    if isinstance(found, str):
        return found
    _checkpoint(progress, "validation", "cp_release_tag", tag=found[0], commit=found[1][:12])
    return found


def _fetch_candidate(path: Path, policy, *, capture: bool):   # noqa: ANN001, ANN202 - SignaturePolicy -> str | InstallResult
    """Fetches from `origin` - the tip of its branch, and in the release mode its tags too - and gives the fetched commit (resolved once: the name FETCH_HEAD is a
    shared file another process could rewrite between two reads), or the failure as an `InstallResult`."""
    command = ["git", "fetch", "--quiet"]
    if policy.release_tags:
        command.append("--tags")
    result = _run([*command, "origin", "HEAD"], cwd=path, capture_output=capture)
    if result.returncode != 0:
        moved = moved_release_tag(path) if policy.release_tags else None
        if moved is not None:
            return InstallResult(False, coded("release_tag_moved", tag=moved), _command_output(result))
        return InstallResult(False, coded("fetch_failed", code=result.returncode), _command_output(result))
    resolved = subprocess.run(["git", "rev-parse", "FETCH_HEAD"], cwd=str(path), check=False, capture_output=True, text=True)
    sha = resolved.stdout.strip() if resolved.returncode == 0 else ""
    if not sha:
        return InstallResult(False, coded("unresolved", path=str(path)))
    return sha


def _release_version_mismatch(release, manifest) -> str | None:   # noqa: ANN001 - tuple | None, ProjectManifest
    """The refusal when the manifest of a signed release tag does not carry the version of the tag (`v1.2.3` must hold version 1.2.3); None otherwise."""
    if release is None:
        return None
    tag = release[0]
    if tag[1:] != manifest.version:
        return coded("release_version_mismatch", tag=tag, version=manifest.version)
    return None


def _ahead_of_release(path: Path, release):   # noqa: ANN001 - tuple | None
    """The notice when the installed checkout is a commit of the branch newer than the newest signed release (installed from main before the releases were
    signed): the release would be a step back, so nothing is changed and the person is told that the next signed release will be installed. None otherwise."""
    if release is None:
        return None
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(path), check=False, capture_output=True, text=True, timeout=30)
    installed = head.stdout.strip() if head.returncode == 0 else ""
    if not installed or installed == release[1]:
        return None
    ancestor = subprocess.run(["git", "merge-base", "--is-ancestor", release[1], installed], cwd=str(path), check=False, capture_output=True, text=True, timeout=30)
    if ancestor.returncode != 0:
        return None
    return coded("ahead_of_release", tag=release[0], installed=installed[:12])


def _warn_if_unsigned(progress: ProgressCallback | None, repo: Path, revision: str, policy) -> None:   # noqa: ANN001 - SignaturePolicy
    """In the warn mode an unsigned revision is installed, and the steps of the window and of the command line say that it is not signed."""
    if policy.required:
        return
    reason = unsigned_reason(repo, revision, policy)
    if reason is not None:
        _checkpoint(progress, "validation", "cp_unsigned_warning", commit=revision[:12], reason=reason)


# well-known
# build-artifact directory names, never carried over by
# _carry_over_local_data() below even though git genuinely considers
# them untracked/ignored - always safe to regenerate, and carrying them
# over would risk a large, slow copy that also contaminates the staging
# clone's own freshly-verified build with stale artifacts. Same real
# convention this ecosystem's own generic tools/build_test.py already
# excludes when walking a checkout.
_NEVER_CARRIED_OVER_DIR_NAMES = {
    ".git", "node_modules", "dist", "build", "target", ".venv", "venv",
    "__pycache__", ".next", ".cache", ".pytest_cache", ".mypy_cache",
}


def _real_untracked_paths(path: Path) -> list[str]:
    """Returns every real path (relative to `path`) this checkout's own
    git considers untracked OR ignored (`git status`'s own `??`/`!!`
    codes) - the exact real local-data shape needs carried over
    into a staging clone, which `git clone --local` never copies (it
    only ever copies the committed object database). Deliberately never
    includes a modified TRACKED file - a genuinely dirty working tree on
    a tracked file already fails clone_or_pull's own `git merge
    --ff-only` step separately, a different real problem this is not
    trying to solve."""
    result = subprocess.run(
        ["git", "status", "--porcelain", "--ignored", "-z"],
        cwd=str(path), check=False, capture_output=True, text=True, encoding="utf-8", errors="surrogateescape",
    )
    if result.returncode != 0 or not result.stdout:
        return []
    paths: list[str] = []
    for entry in result.stdout.split("\0"):
        if len(entry) < 4:
            continue
        status_code, rel_path = entry[:2], entry[3:]
        if status_code in ("??", "!!"):
            paths.append(rel_path)
    return paths


class DirtyCheckError(RuntimeError):
    """(shared with HYDRA-UMC-OPS-AGENT's own sibling helper): `git
    status` itself failed to run against a checkout (not a git
    repository, git missing from PATH, a permissions/IO error, ...) -
    see `_tracked_dirty_paths()`'s own docstring for why this must never
    be read as "no dirty files found". Nothing was touched."""

    def __init__(self, message: str, *, exit_code: int = 0, detail: str = "") -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.detail = detail


def _tracked_dirty_paths(path: Path) -> list[str]:
    """Returns every real path (relative to `path`) this checkout's own
    git considers a TRACKED file with a real uncommitted change - staged
    or not (`git status --porcelain`'s own status codes other than
    `??`/`!!`, which _real_untracked_paths() already owns).

    this
    module's own docstring used to claim "a real local edit... fails
    loudly with git's own error instead of being silently discarded" -
    true only for the older verify_build=False in-place `git merge
    --ff-only` path. Once moved the default (verify_build=True)
    flow to an isolated staging clone, that claim silently stopped being
    true: `git clone --local` only ever copies the COMMITTED object
    database, so a real uncommitted edit to an already-tracked file
    lives ONLY in `path`'s own working tree and is invisible to the
    fresh, clean staging clone - its own `git merge --ff-only` always
    succeeds (nothing there conflicts), the build succeeds, and
    promotion renames the dirty original aside to `.backup`, so the
    real edit survives only there while this function's own caller
    still reports `ok=True`. Checked explicitly, upfront, so this can
    fail loudly again before any staging work happens at all - matching
    what the docstring already promised.

    (P0, shared with OPS-AGENT's own sibling helper): a `git
    status` that fails to even RUN (returncode != 0) used to be treated
    exactly like "ran fine, found nothing dirty" - the one real
    uncommitted edit this function exists to catch became invisible the
    moment the check itself broke. Raises DirtyCheckError instead: not
    being able to verify clean is not the same as clean."""
    result = subprocess.run(
        ["git", "status", "--porcelain", "-z"],
        cwd=str(path), check=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if result.returncode != 0:
        raise DirtyCheckError(
            f"could not verify {path} has no uncommitted changes - `git status` itself failed "
            f"(exit {result.returncode}): {result.stderr.strip() or '(no stderr)'}",
            exit_code=result.returncode,
            detail=result.stderr.strip() or "(no stderr)",
        )
    if not result.stdout:
        return []
    paths: list[str] = []
    for entry_text in result.stdout.split("\0"):
        if len(entry_text) < 4:
            continue
        status_code, rel_path = entry_text[:2], entry_text[3:]
        if status_code in ("??", "!!"):
            continue  # real untracked/ignored data - _carry_over_local_data()'s own concern, not a rejection reason
        paths.append(rel_path)
    return paths


def _skip_build_folders(_directory: str, names: list[str]) -> list[str]:
    """copytree `ignore`: build and cache folders nested inside a carried folder are regenerated, never copied."""
    return [name for name in names if name in _NEVER_CARRIED_OVER_DIR_NAMES]


def _copy_without_replacing(source: str, destination: str) -> None:
    """copytree `copy_function`: a file that already exists in the staging clone (the candidate versions it) is not overwritten; links are copied as links."""
    if not Path(destination).exists() and not Path(destination).is_symlink():
        copy2(source, destination, follow_symlinks=False)


def _carry_over_releases(old_path: Path, new_path: Path) -> None:
    """Copies the `dist` folder of a checkout, where its packaged releases are
    kept, into the checkout that takes its place. A build can be made again; a
    published release cannot, and the old checkout ends up as a backup that is
    removed when newer ones exist. A file the new checkout already has is left
    as it is. Done after the candidate was built, so that a build which empties
    `dist` cannot take the releases with it."""
    source = old_path / "dist"
    if source.is_dir() and not source.is_symlink():
        copytree(source, new_path / "dist", dirs_exist_ok=True, symlinks=True, copy_function=_copy_without_replacing)


_MOUNT_POINT_TAG = 0xA0000003


def _is_link(path: Path) -> bool:
    """A symbolic link, or a Windows junction: a folder that only leads to another one."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) == _MOUNT_POINT_TAG


def _recreate_link(source: Path, destination: Path) -> None:
    """Makes `destination` lead where `source` leads. Raises OSError when it cannot, or when something else is already there."""
    target = os.readlink(source)
    if _is_link(destination):
        return
    if destination.exists():
        if not (destination.is_dir() and not any(destination.iterdir())):
            raise OSError(f"{source.name} is a link to {target}, and the new version ships something of that name")
        destination.rmdir()
    destination.parent.mkdir(parents=True, exist_ok=True)
    if os.lstat(source).st_mode & stat.S_IFLNK == stat.S_IFLNK:
        os.symlink(target, destination, target_is_directory=source.is_dir())
    else:
        import _winapi

        _winapi.CreateJunction(target.removeprefix("\\\\?\\"), str(destination))


def _local_data_files(root: Path) -> dict[str, tuple[object, ...]]:
    """Every local file and link of a checkout with a mark that changes when its content does (size and time, or where the link leads)."""
    found: dict[str, tuple[object, ...]] = {}

    def note(item: Path) -> None:
        try:
            if _is_link(item):
                found[item.relative_to(root).as_posix()] = ("link", os.readlink(item))
            else:
                info = item.stat()
                found[item.relative_to(root).as_posix()] = ("file", info.st_size, info.st_mtime_ns)
        except OSError:
            pass  # gone between the listing and the look

    for rel_path in _real_untracked_paths(root):
        if any(part in _NEVER_CARRIED_OVER_DIR_NAMES for part in rel_path.replace("\\", "/").split("/")):
            continue
        source = root / rel_path
        if _is_link(source) or source.is_file():
            note(source)
            continue
        for folder, folders, files in os.walk(source):
            for name in list(folders):
                child = Path(folder) / name
                if name in _NEVER_CARRIED_OVER_DIR_NAMES:
                    folders.remove(name)
                elif _is_link(child):
                    folders.remove(name)
                    note(child)
            for name in files:
                note(Path(folder) / name)
    return found


def _carry_late_changes(old_path: Path, staging_path: Path, before: Mapping[str, tuple[object, ...]]) -> bool:
    """Brings over what changed in the installation since `before` (the program may be running while the candidate is built).
    Returns False when it is still changing afterwards: then the candidate must not take its place."""
    now = _local_data_files(old_path)
    listed = _run(["git", "ls-files", "-z"], cwd=staging_path, capture_output=True)
    if listed.returncode != 0:
        raise OSError("the files of the new version cannot be listed")
    versioned = set((listed.stdout or "").split("\0"))
    for rel_path, mark in now.items():
        if before.get(rel_path) == mark or rel_path in versioned:
            continue
        source, destination = old_path / rel_path, staging_path / rel_path
        if mark[0] == "link":
            _recreate_link(source, destination)
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        if _is_link(destination):
            destination.unlink()
        copy2(source, destination)
    for rel_path in set(before) - set(now):
        if rel_path not in versioned and not (old_path / rel_path).exists() and (staging_path / rel_path).is_file():
            (staging_path / rel_path).unlink()
    return _local_data_files(old_path) == now


def _carry_over_local_data(old_path: Path, staging_path: Path, *, progress: ProgressCallback | None = None) -> None:
    """Copies every real untracked/ignored file or directory from
    `old_path` into `staging_path` before the candidate is built or
    promoted.

    a real
    project's own operational data living inside its checkout (`data/
    settings.json`, `data/users.json`, a real sqlite file, TLS material a
    project generated for itself, ...) is exactly the shape of file `git
    clone --local` never copies at all - it only ever copies the
    committed object database. Reproduced with a real untracked file
    dropped into a real git checkout before an update: the promoted
    checkout was missing it entirely afterward, while the (kept, never
    deleted) `.backup` checkout still had it - a real, silent data loss
    on every update of a project that keeps any real local state inside
    its own checkout, which describes most services in this ecosystem
    (see this module's own header comment on why relocating that data
    outside every checkout entirely is real, separate, future work this
    fix does not attempt)."""
    carried = 0
    for rel_path in _real_untracked_paths(old_path):
        if any(part in _NEVER_CARRIED_OVER_DIR_NAMES for part in rel_path.replace("\\", "/").split("/")):
            continue
        source = old_path / rel_path
        if _is_link(source):
            # a data folder kept elsewhere stays there: the new checkout gets the same link, never a copy of what is behind it
            _recreate_link(source, staging_path / rel_path)
            carried += 1
            continue
        if not source.exists():
            continue  # a real race (removed between `git status` and now) - nothing left to carry
        destination = staging_path / rel_path
        destination.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            copytree(source, destination, dirs_exist_ok=True, symlinks=True, ignore=_skip_build_folders, copy_function=_copy_without_replacing)
        elif destination.exists() or destination.is_symlink():
            continue  # the candidate versions a file of this name: what it ships stays, the local copy remains in the backup
        else:
            copy2(source, destination, follow_symlinks=False)
        carried += 1
    if carried:
        _checkpoint(progress, "validation", "cp_carried", count=carried)


#: Folders whose content is made again by a build or a run: nobody keeps data there, so they are not worth a word.
_REGENERATED_DIR_NAMES = {".git", "node_modules", ".venv", "venv", "__pycache__", ".next", ".cache", ".pytest_cache", ".mypy_cache"}
#: Build output folders: a file of these that the new version lacks is named, one that it has rebuilt is not.
_BUILD_DIR_NAMES = {"build", "target"}
_LISTED_FILES = 10


def _left_behind(old_path: Path, new_path: Path) -> list[str]:
    """The local files of the installation in use that the candidate does not hold as they are: a name that the new version ships
    with other content, and what sits in a build folder and was not made again. They stay in the kept installation."""
    left: list[str] = []
    for rel_path in _real_untracked_paths(old_path):
        top = old_path / rel_path
        if _is_link(top) or rel_path.split("/")[0] == "dist":
            continue
        found = [top] if top.is_file() else []
        for folder, folders, files in os.walk(top):
            folders[:] = [name for name in folders if name not in _REGENERATED_DIR_NAMES and not _is_link(Path(folder) / name)]
            found.extend(Path(folder) / name for name in files)
        for source in found:
            relative = source.relative_to(old_path)
            parts = relative.parts
            if any(part in _REGENERATED_DIR_NAMES for part in parts):
                continue
            destination = new_path / relative
            try:
                built = any(part in _BUILD_DIR_NAMES for part in parts[:-1])
                if destination.is_file() and (built or same_content(source, destination, shallow=False)):
                    continue
            except OSError:
                pass
            left.append(relative.as_posix())
    return sorted(left)


def _shown(names: list[str]) -> str:
    return ", ".join(names[:_LISTED_FILES]) + (f" (+{len(names) - _LISTED_FILES})" if len(names) > _LISTED_FILES else "")


def _local_only_work(path: Path, fetched: str) -> str | None:
    """Stashes and commits that exist only in this checkout: the new copy is a clone, which has neither. None when there are none."""
    stashes = subprocess.run(["git", "stash", "list"], cwd=str(path), check=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    commits = subprocess.run(
        ["git", "rev-list", "--count", "--branches", "--not", fetched, "--remotes", "--tags"],
        cwd=str(path), check=False, capture_output=True, text=True, timeout=60,
    )
    if stashes.returncode != 0 or commits.returncode != 0:
        return "git could not list them"
    held = len(stashes.stdout.splitlines())
    own = int(commits.stdout.strip() or 0)
    if not held and not own:
        return None
    return f"stashes: {held}, commits: {own}"


def _folder_size(path: Path) -> int:
    total = 0
    for folder, folders, files in os.walk(path):
        folders[:] = [name for name in folders if not _is_link(Path(folder) / name)]
        for name in files:
            try:
                total += os.lstat(os.path.join(folder, name)).st_size
            except OSError:
                pass
    return total


#: Room asked for on top of the copy of the installation, for what the build writes.
_DISK_MARGIN_BYTES = 100 * 1024 * 1024


def _validated_manifest_text(text: str, entry: ProjectEntry) -> ProjectManifest:
    """Parse the repository-owned manifest used as an update precondition.

    The updater never treats a Git revision as deployable merely because it
    can be fetched. It must still identify itself as the project selected by
    the operator and retain a valid public manifest.
    """
    return parse_manifest(text, expected_name=entry.name)


def _version_tuple(manifest: ProjectManifest) -> tuple[int, int, int, int]:
    parts = [int(part) for part in manifest.version.split(".")]
    parts += [0] * (4 - len(parts))  # a missing fourth component compares as 0
    return tuple(parts)  # type: ignore[return-value]


def _manifest_from_revision(path: Path, revision: str, entry: ProjectEntry) -> ProjectManifest:
    """Read a manifest from Git without modifying the working tree."""
    result = subprocess.run(
        ["git", "show", f"{revision}:eh3d.project.json"],
        cwd=str(path),
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise ManifestValidationError("candidate revision has no readable eh3d.project.json")
    return _validated_manifest_text(result.stdout, entry)


def clone_or_pull(
    entry: ProjectEntry,
    workspace_root: Path,
    *,
    verify_build: bool = True,
    progress: ProgressCallback | None = None,
) -> InstallResult:
    """git clone if this project isn't checked out yet under
    workspace_root, otherwise `git -C <path> fetch` followed by a real
    `git merge --ff-only FETCH_HEAD` - never a force-push-style reset.
    Before that fast-forward, the updater validates the fetched revision's
    repository-owned manifest and rejects a lower version, so an update
    cannot silently become a rollback. A real local edit a developer made
    (this tool is meant to also run on a dev machine, not only the real
    CM5) fails loudly instead of being silently discarded - explicitly
    checked upfront (see _tracked_dirty_paths()'s own docstring for why
    this can no longer be left to git's own `merge --ff-only` error:
    that used to be true, but stopped being true the moment verify_build
    defaulted to the isolated staging-clone flow below, ).

    (P1):
    updating an EXISTING checkout used to merge the candidate straight
    into `path`, then leave building it to a separate step
    (install_or_update's own run_build_script call) - a build failure
    there left new sources merged into `path` sitting next to the
    PREVIOUS build's artifacts, an inconsistent install with no rollback.
    With verify_build=True (the default), the candidate is instead
    cloned+merged+built in a fully independent staging clone FIRST -
    `path` is never touched at all until that build actually succeeds -
    then promoted into place via two back-to-back directory renames
    (each individually atomic on the same filesystem; the previous
    installation is kept, not deleted, at `<name>.backup`, so an
    operator can restore it by hand if the new version misbehaves
    despite building fine). A build failure - or a crash, full disk, or
    diverged/dirty checkout at any point before that final promotion -
    leaves `path` completely untouched and still the operative
    installation. verify_build=False skips all of this and restores the
    exact old in-place-merge behavior, for a caller that intentionally
    doesn't want a build (matching install_or_update's own `build=False`
    path)."""
    path = workspace_root / entry.name
    _checkpoint(progress, "preflight", "cp_workspace")
    if not path.exists():
        # Clone to a sibling staging path first.  A failed network transfer or
        # malformed remote must not leave a partial directory that the next
        # operator run mistakes for a real installation.  rename() is atomic
        # inside workspace_root and we never remove a path we did not create.
        staging_path = workspace_root / f".{entry.name}.clone-{uuid4().hex}"
        _checkpoint(progress, "source", "cp_clone_staging")
        result = _run(
            ["git", "clone", github_repo_url(entry), str(staging_path)],
            cwd=workspace_root,
            capture_output=progress is not None,
        )
        if result.returncode != 0:
            _rmtree_best_effort(staging_path)
            return InstallResult(False, coded("clone_failed", code=result.returncode), _command_output(result))
        policy = current_policy()
        _warn_if_policy_invalid(progress, policy)
        release = _release_or_refusal(progress, staging_path, policy)
        if isinstance(release, str):
            _rmtree_best_effort(staging_path)
            return InstallResult(False, coded("clone_refused_signature", reason=release))
        if release is not None:
            # the clone is put on the commit of the signed release, never left on the tip of the branch
            moved = _run(["git", "reset", "--quiet", "--hard", release[1]], cwd=staging_path, capture_output=progress is not None)
            if moved.returncode != 0:
                _rmtree_best_effort(staging_path)
                return InstallResult(False, coded("clone_refused_signature", reason=f"could not check out {release[0]}"), _command_output(moved))
        refused = verify_revision(staging_path, "HEAD", policy)
        if refused:
            _rmtree_best_effort(staging_path)
            return InstallResult(False, coded("clone_refused_signature", reason=refused))
        _warn_if_unsigned(progress, staging_path, "HEAD", policy)
        try:
            _checkpoint(progress, "validation", "cp_validate_fetched")
            cloned = _manifest_from_revision(staging_path, "HEAD", entry)
        except ManifestValidationError as exc:
            _rmtree_best_effort(staging_path)
            return InstallResult(False, coded("clone_manifest_invalid", reason=str(exc)))
        mismatch = _release_version_mismatch(release, cloned)
        if mismatch:
            _rmtree_best_effort(staging_path)
            return InstallResult(False, coded("clone_refused_signature", reason=mismatch))
        if path.exists():
            _rmtree_best_effort(staging_path)
            return InstallResult(False, coded("path_appeared", path=str(path)))
        staging_path.replace(path)
        _checkpoint(progress, "validation", "cp_clone_promoted")
        return InstallResult(True, coded("cloned", path=str(path)))

    if not (path / ".git").is_dir():
        return InstallResult(False, coded("not_git", path=str(path)))

    try:
        _checkpoint(progress, "preflight", "cp_validate_installed")
        installed = _manifest_from_revision(path, "HEAD", entry)
    except ManifestValidationError as exc:
        return InstallResult(False, coded("installed_manifest_invalid", reason=str(exc)))

    # refuse upfront, before any fetch/staging work, if a real
    # tracked file has a genuine uncommitted edit - see
    # _tracked_dirty_paths()'s own docstring for exactly why the
    # staging-clone flow below can no longer be trusted to catch this
    # itself. Applies to both verify_build values - a caller intending
    # the older in-place-merge path (verify_build=False) never wanted
    # a real local edit silently discarded either.
    try:
        dirty = _tracked_dirty_paths(path)
    except DirtyCheckError as exc:
        return InstallResult(False, coded("dirty_check_failed", path=str(path), code=exc.exit_code, detail=exc.detail))
    if dirty:
        preview = ", ".join(dirty[:5]) + (f" (+{len(dirty) - 5} more)" if len(dirty) > 5 else "")
        return InstallResult(False, coded("dirty", path=str(path), preview=preview))

    foreign = _foreign_origin(path, entry)
    if foreign is not None:
        return InstallResult(False, foreign)

    # Fetch first and inspect FETCH_HEAD before changing the operator's
    # working tree. This prevents a malformed or older remote manifest from
    # becoming an installed downgrade merely because Git can fast-forward it.
    _checkpoint(progress, "source", "cp_fetching")
    policy = current_policy()
    _warn_if_policy_invalid(progress, policy)
    fetched = _fetch_candidate(path, policy, capture=progress is not None)
    if isinstance(fetched, InstallResult):
        return fetched
    release = _release_or_refusal(progress, path, policy)
    if isinstance(release, str):
        return InstallResult(False, coded("remote_refused_signature", reason=release))
    candidate_sha = release[1] if release is not None else fetched
    refused = verify_revision(path, candidate_sha, policy)
    if refused:
        return InstallResult(False, coded("remote_refused_signature", reason=refused))
    _warn_if_unsigned(progress, path, candidate_sha, policy)
    try:
        _checkpoint(progress, "validation", "cp_check_candidate")
        candidate = _manifest_from_revision(path, candidate_sha, entry)
    except ManifestValidationError as exc:
        return InstallResult(False, coded("remote_manifest_invalid", reason=str(exc)))
    mismatch = _release_version_mismatch(release, candidate)
    if mismatch:
        return InstallResult(False, coded("remote_refused_signature", reason=mismatch))
    # installed from the branch, newer than the newest signed release: kept as it is until the next signed release (never a step back, never an error)
    ahead = _ahead_of_release(path, release)
    if ahead is not None:
        _checkpoint(progress, "validation", "cp_ahead_of_release", tag=release[0])
        return InstallResult(True, ahead)
    if _version_tuple(candidate) < _version_tuple(installed):
        return InstallResult(False, coded("anti_rollback", candidate=candidate.version, installed=installed.version))
    if _version_tuple(candidate) == _version_tuple(installed):
        # the same version number with other content: it is installed as before, but the person is told that nothing was bumped
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=str(path), check=False, capture_output=True, text=True, timeout=30)
        installed_sha = head.stdout.strip() if head.returncode == 0 else ""
        if installed_sha and installed_sha == candidate_sha and verify_build:
            # building it again would only push the earlier version out of the kept installations
            return InstallResult(True, coded("already_current", path=str(path), version=installed.version, commit=candidate_sha[:12]))
        if installed_sha and installed_sha != candidate_sha:
            from .settings import require_version_bump

            if require_version_bump():
                return InstallResult(False, coded("version_not_bumped", version=installed.version, installed=installed_sha[:12], candidate=candidate_sha[:12]))
            _checkpoint(progress, "validation", "cp_same_version_new_commit", installed=installed_sha[:12], candidate=candidate_sha[:12], version=installed.version)

    if not verify_build:
        _checkpoint(progress, "validation", "cp_merge_in_place")
        result = _run(
            ["git", "merge", "--ff-only", candidate_sha],
            cwd=path,
            capture_output=progress is not None,
        )
        if result.returncode != 0:
            return InstallResult(False, coded("merge_failed", code=result.returncode), _command_output(result))
        return InstallResult(True, coded("pulled", path=str(path)))

    # prove the candidate actually builds in a fully independent
    # staging clone BEFORE touching `path` at all - see this function's
    # own docstring. Resolved as a real SHA (not the name "FETCH_HEAD",
    # which means something different in every repo) BEFORE staging even
    # exists: `path`'s FETCH_HEAD already names this exact commit, and
    # `git clone --local` below copies `path`'s whole object database, so
    # that commit is already a real, present object in the staging clone
    # even though nothing there points to it yet - no second fetch
    # needed, and no dependency on staging's own "origin" (which `git
    # clone` would otherwise point at `path` itself, not path's real
    # upstream - fetching "origin" there would silently fetch nothing
    # new and validate the WRONG, stale candidate).
    own_work = _local_only_work(path, fetched)
    if own_work is not None:
        return InstallResult(False, coded("local_work", path=str(path), detail=own_work))
    needed, free = _folder_size(path) + _DISK_MARGIN_BYTES, disk_usage(workspace_root).free
    if free < needed:
        return InstallResult(False, coded("disk_space", path=str(workspace_root), need=needed // (1024 * 1024), free=free // (1024 * 1024)))

    staging_path = workspace_root / f".{entry.name}.update-{uuid4().hex}"
    _checkpoint(progress, "source", "cp_clone_for_verify")
    # --no-hardlinks: a plain `git clone --local` hardlinks object files
    # from `path` on the same volume by default - real, reproducible
    # testing on Windows found that a build script running INSIDE the
    # staging clone can leave those hardlinked objects genuinely
    # undeletable afterward (WinError 5, not a transient lock - retrying
    # does not help), silently leaving an orphaned `.{name}.update-*`
    # directory behind in workspace_root forever. A full copy costs a
    # little more local disk I/O (still no network - this is a same-
    # filesystem clone either way) in exchange for staging actually being
    # a fully independent directory that can always be cleaned up.
    result = _run(
        ["git", "clone", "--local", "--no-hardlinks", str(path), str(staging_path)],
        cwd=workspace_root,
        capture_output=progress is not None,
    )
    if result.returncode != 0:
        _rmtree_best_effort(staging_path)
        return InstallResult(False, coded("staging_clone_failed", code=result.returncode, path=str(path)), _command_output(result))

    # `git
    # clone --local` above points the new clone's own `origin` remote at
    # the LOCAL SOURCE PATH it was cloned from (`path`, the installation
    # about to be renamed aside) - never at this project's real GitHub
    # upstream. Left uncorrected, the checkout this staging clone becomes
    # once promoted below would have `origin` pointing at itself, so
    # every FUTURE `git fetch origin` here would fetch nothing new,
    # silently and permanently stopping this checkout from ever
    # discovering a real update again. Reset to the real upstream
    # immediately, before build/promotion, so staging is a faithful
    # preview of the checkout it is about to become in every respect,
    # not just source content.
    real_origin_url = github_repo_url(entry)
    result = _run(["git", "remote", "set-url", "origin", real_origin_url], cwd=staging_path, capture_output=progress is not None)
    if result.returncode != 0:
        _rmtree_best_effort(staging_path)
        return InstallResult(False, coded("remote_restore_failed", code=result.returncode, path=str(path)), _command_output(result))

    # carry
    # over the installed checkout's own real local data BEFORE building/
    # promoting - see _carry_over_local_data()'s own docstring for the
    # real gap this closes. Done before the build below (not merely
    # before promotion) so a build-test script that reads this project's
    # own real local files during verification sees the same real data
    # the promoted checkout will actually run against.
    _checkpoint(progress, "validation", "cp_merge_staging")
    result = _run(["git", "merge", "--ff-only", candidate_sha], cwd=staging_path, capture_output=progress is not None)
    if result.returncode != 0:
        _rmtree_best_effort(staging_path)
        return InstallResult(False, coded("staging_merge_failed", code=result.returncode, path=str(path)), _command_output(result))

    # the merge comes first: a local untracked file that the new version starts to version would otherwise stop `git merge` for good
    seen_before = _local_data_files(path)
    try:
        _carry_over_local_data(path, staging_path, progress=progress)
    except (OSError, ShutilError) as exc:
        _rmtree_best_effort(staging_path)
        return InstallResult(False, coded("local_data_failed", path=str(path), error=str(exc)))

    _checkpoint(progress, "build", "cp_build_isolated")
    build_result = _run_build_script_at(staging_path, progress=progress)
    if not build_result.ok and build_result.unavailable and accepts_unavailable_validation():
        _checkpoint(progress, "build", "cp_build_unavailable_accepted")
        build_result = InstallResult(True, build_result.message, build_result.output)
    if not build_result.ok:
        _rmtree_best_effort(staging_path)
        return InstallResult(False, coded("candidate_build_failed", path=str(path), detail=build_result.message), build_result.output)
    restore_tracked_changes(staging_path, progress=progress)
    try:
        _carry_over_releases(path, staging_path)
    except (OSError, ShutilError) as exc:
        # without its releases the new checkout is not put in place: nothing was changed
        _rmtree_best_effort(staging_path)
        return InstallResult(False, coded("set_aside_failed", path=str(path), error=str(exc)), build_result.output)
    try:
        settled = _carry_late_changes(path, staging_path, seen_before)
    except (OSError, ShutilError) as exc:
        _rmtree_best_effort(staging_path)
        return InstallResult(False, coded("local_data_failed", path=str(path), error=str(exc)), build_result.output)
    if not settled:
        _rmtree_best_effort(staging_path)
        return InstallResult(False, coded("local_data_changing", path=str(path)), build_result.output)

    # The one real promotion step: swap the previous installation aside
    # (kept, never deleted - see this function's own docstring) and move
    # the proven-buildable staging clone into its place. Both are plain
    # directory renames on the same filesystem/volume, so each one
    # individually is atomic; the only remaining unsafe window is the
    # brief gap between these two renames (a crash exactly there would
    # leave `path` genuinely missing) - vastly narrower than before,
    # where the unsafe window spanned the entire build.
    #
    # (P1; honest,
    # bounded mitigation, not the full transactional journal/rollback
    # the finding's own acceptance criteria describes - that needs
    # designing once, shared with HYDRA-UMC-OPS-AGENT's own
    # canary_deploy.py, as real, separate future work): two real gaps
    # existed here. First, `backup_path` reused the SAME fixed name
    # every promotion (`rmtree(backup_path, ...)` right before renaming
    # into it) - a second install after a first one already failed
    # partway would silently delete the ONLY recoverable copy of the
    # previous installation before even attempting the new promotion.
    # Now unique per attempt (`.backup-<uuid>`, matching OPS-AGENT's own
    # fix), never overwriting an earlier backup. Second, a crash or
    # exception in the narrow gap between the two renames used to leave
    # NO active checkout at `path` at all, with no attempt to recover -
    # now a best-effort self-heal: if the second rename fails, this
    # immediately tries to rename the backup back to `path` so a real
    # installation still exists, rather than silently leaving neither a
    # live checkout nor a clear indication of which path holds the real
    # one.
    backup_path = workspace_root / f"{entry.name}.backup-{uuid4().hex[:8]}"
    left = _left_behind(path, staging_path)
    notes = [coded("not_carried", backup=str(backup_path), files=_shown(left))] if left else []
    sha_label = candidate_sha[:12]
    # a service is only expected to answer after the update when it answered before it: one that was not running says nothing about the new version
    health_url = _health_check_url_for(entry)
    if health_url and rollback.answers(health_url) is not None:
        _checkpoint(progress, "validation", "cp_health_not_running", url=health_url)
        health_url = None
    _checkpoint(progress, "validation", "cp_promoting")
    try:
        # written before the first rename, so that a cut from here on is finished or undone by the next run
        rollback.begin(workspace_root, entry.name, backup=backup_path.name, health_url=health_url)
        path.rename(backup_path)
    except OSError as exc:
        # Something has a file of the installation open (the tool running, a terminal inside the folder, an editor): nothing was changed and the candidate is thrown away.
        rollback.end(workspace_root, entry.name)
        _rmtree_best_effort(staging_path)
        return InstallResult(False, coded("set_aside_failed", path=str(path), error=str(exc)), build_result.output)
    try:
        # The folder keeps the modification time of the files inside it; the
        # retention rule orders backups by when they were made.
        os.utime(backup_path, None)
    except OSError:
        pass
    try:
        staging_path.rename(path)
    except OSError as exc:
        try:
            backup_path.rename(path)
        except OSError:
            return InstallResult(False, coded("promotion_double_failure", path=str(path), backup=str(backup_path), error=str(exc)), build_result.output)
        rollback.end(workspace_root, entry.name)
        return InstallResult(False, coded("promotion_restored", error=str(exc), path=str(path), staging=str(staging_path)), build_result.output)
    rollback.set_phase(workspace_root, entry.name, rollback.PHASE_PROMOTED)
    # moving the folders is not yet a working update: the configured start check and the service that was answering are asked
    problem = rollback.checkout_problem(entry.name, path)
    service_problem = None
    if problem is None and health_url:
        service_problem = rollback.wait_for_service(health_url)
    if problem is not None or service_problem is not None:
        try:
            failed_kept = rollback.put_back(workspace_root, entry.name)
        except OSError:
            failed_kept = None
        if failed_kept is None:
            return InstallResult(
                False,
                coded("start_failed", path=str(path), version=candidate.version, commit=sha_label, reason=str(problem or service_problem), backup=str(backup_path)),
                build_result.output,
            )
        if problem is not None:
            return InstallResult(
                False,
                coded("start_rolled_back", path=str(path), version=candidate.version, commit=sha_label, reason=problem, failed=str(failed_kept)),
                build_result.output,
            )
        return InstallResult(
            False,
            coded("health_rolled_back", path=str(path), version=candidate.version, commit=sha_label, url=health_url, reason=str(service_problem), failed=str(failed_kept)),
            build_result.output,
        )
    rollback.end(workspace_root, entry.name)
    if health_url:
        # nothing restarted the service, so the one that answers is the program that was running before: never called a check of the new version
        return InstallResult(
            True,
            coded("updated_health", path=str(path), version=candidate.version, commit=sha_label, url=health_url, backup=str(backup_path)),
            build_result.output,
            notes=notes,
        )
    return InstallResult(
        True,
        coded("updated", path=str(path), version=candidate.version, commit=sha_label, backup=str(backup_path)),
        build_result.output,
        notes=notes,
    )


def find_build_test_script(path: Path) -> Path | None:
    """The script that checks a checkout: its ``build-test`` script, or else the ``test`` script that every repository of the suite has."""
    import os
    windows = os.name == "nt"
    for name in (
        BUILD_TEST_SCRIPT_WINDOWS if windows else BUILD_TEST_SCRIPT_POSIX,
        FALLBACK_TEST_SCRIPT_WINDOWS if windows else FALLBACK_TEST_SCRIPT_POSIX,
    ):
        candidate = path / name
        if candidate.is_file():
            return candidate
    return None


def run_build_script(
    entry: ProjectEntry,
    workspace_root: Path,
    *,
    progress: ProgressCallback | None = None,
) -> InstallResult:
    return _run_build_script_at(workspace_root / entry.name, progress=progress)


def _run_build_script_at(path: Path, *, progress: ProgressCallback | None = None) -> InstallResult:
    """The real work behind run_build_script(), taking an explicit path
    instead of deriving one from workspace_root/entry.name - shared with
    clone_or_pull's own staging-clone build verification, which
    needs to build a candidate sitting in a temporary staging directory,
    not (yet) the real installed checkout."""
    script = find_build_test_script(path)
    if script is None:
        return InstallResult(False, coded("no_build_script", path=str(path)), unavailable=True)

    if os.name == "nt":
        # by name, from the folder itself: a full path with `&` in it would be read by cmd as two commands
        cmd = ["cmd", "/c", f".\\{script.name}"]
    else:
        cmd = ["bash", str(script)]

    _checkpoint(progress, "build", "cp_run_script", script=script.name)
    result = _run(cmd, cwd=path, capture_output=progress is not None)
    if result.returncode == BUILD_TEST_UNAVAILABLE_EXIT:
        return InstallResult(False, coded("script_unavailable", script=script.name), _command_output(result), unavailable=True)
    if result.returncode != 0:
        return InstallResult(False, coded("script_failed", script=script.name, code=result.returncode), _command_output(result))
    return InstallResult(True, coded("script_ok", script=script.name), _command_output(result))


def accepts_unavailable_validation() -> bool:
    """Whether an install may go on when the build-test says it cannot validate (a missing tool). Off unless the person turned it on:
    the setting validation_unavailable set to accept, or EH3D_UPDATER_ACCEPT_UNAVAILABLE_VALIDATION=1."""
    from .settings import load_settings

    return load_settings().get("validation_unavailable") == "accept" or os.environ.get("EH3D_UPDATER_ACCEPT_UNAVAILABLE_VALIDATION") == "1"


def restore_tracked_changes(path: Path, *, progress: ProgressCallback | None = None) -> list[str]:
    """A build-test is meant to leave the tree as it found it. When it changed a file that git tracks, the file is put back to the committed
    content (so the checkout stays clean and the next update is not refused for local changes), and the checkpoint says which ones. Returns the paths."""
    status = _run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=path, capture_output=True)
    if status.returncode != 0:
        return []
    changed = [line[3:].strip().strip('"') for line in (status.stdout or "").splitlines() if line.strip()]
    if not changed:
        return []
    restored = _run(["git", "checkout", "--", "."], cwd=path, capture_output=True)
    if restored.returncode != 0:
        return []
    shown = ", ".join(changed[:5]) + (", ..." if len(changed) > 5 else "")
    _checkpoint(progress, "build", "cp_build_restored_files", count=len(changed), files=shown)
    return changed


class InstallError(Exception):
    """A failure that has a message for the person (a command that cannot be started, say), not a bug."""


_LOCK_DIRECTORY = ".eh3d-updater"
_LOCK_FILENAME = "lock"


@contextmanager
def workspace_lock(workspace_root: Path) -> Iterator[None]:
    """Holds an exclusive, operating-system level lock on the workspace for
    the duration of one install or update, so two instances (a window and a
    command line run, or two windows) can never work on the same checkout at
    once. The lock is released by the operating system if the process dies,
    so a crash never leaves a stale lock behind. Raises InstallError when
    another instance holds it."""
    directory = workspace_root / _LOCK_DIRECTORY
    try:
        directory.mkdir(parents=True, exist_ok=True)
        handle = open(directory / _LOCK_FILENAME, "a+b")
    except OSError as exc:
        raise InstallError(coded("lock_create_failed", path=str(directory), error=str(exc))) from exc
    busy = InstallError(coded("lock_busy"))
    try:
        # A few short retries: the operating system may take a moment to
        # release a lock whose previous holder has only just finished.
        for attempt in range(6):
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if attempt == 5:
                    raise busy from None
                time.sleep(0.1)
        try:
            yield
        finally:
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
    finally:
        handle.close()


def is_running_checkout(path: Path) -> bool:
    """True when `path` is the checkout this very program is running from.
    Replacing it while it runs cannot work (on Windows its files are open,
    and its environment would be swapped underneath it)."""
    try:
        running = Path(__file__).resolve()
        return running.is_relative_to(path.resolve())
    except (OSError, ValueError):
        return False


def install_with_dependencies(
    entry: ProjectEntry,
    workspace_root: Path,
    known: "Mapping[str, ProjectEntry]",
    *,
    build: bool = True,
    progress: ProgressCallback | None = None,
) -> list[InstallResult]:
    """`install_or_update` for a project that may need sibling repositories (`depends_on`): the ones that are missing are installed first, in dependency order, and the
    run stops at the first failure. `known` holds every project the updater knows (installed or listed on GitHub). Used by the command line and by both windows."""
    needed: list[ProjectEntry] = []
    if entry.depends_on:
        try:
            order = install_order(entry.name, {name: item.depends_on for name, item in known.items()})
        except DependencyError as exc:
            return [InstallResult(False, f"Cannot work out what {entry.name} needs: {exc}")]
        needed = [known[name] for name in order[:-1] if not (workspace_root / name).is_dir()]
    results: list[InstallResult] = []
    for sibling in needed:
        step = install_or_update(sibling, workspace_root, build=build, progress=progress)
        results.extend(step)
        if not all(item.ok for item in step):
            return results
    results.extend(install_or_update(entry, workspace_root, build=build, progress=progress))
    return results


def install_or_update(
    entry: ProjectEntry,
    workspace_root: Path,
    *,
    build: bool = True,
    progress: ProgressCallback | None = None,
) -> list[InstallResult]:
    """The same flow, with nothing escaping: any failure is a result with its message. The window runs this in a thread, and an exception that left it would never emit its
    result - the buttons stayed disabled for ever and nothing was written down."""
    try:
        return _install_or_update(entry, workspace_root, build=build, progress=progress)
    except InstallError as exc:
        return [InstallResult(False, exc.args[0] if exc.args else str(exc))]
    except Exception as exc:  # noqa: BLE001 - the whole point is that nothing gets out
        import logging
        import traceback
        logging.getLogger("eh3d_updater.gui").error("unexpected error installing %s: %s", entry.name, traceback.format_exc())
        return [InstallResult(False, coded("unexpected", error=str(exc)), traceback.format_exc())]


def _install_or_update(
    entry: ProjectEntry,
    workspace_root: Path,
    *,
    build: bool = True,
    progress: ProgressCallback | None = None,
) -> list[InstallResult]:
    """The full manual install/update flow for ONE project - never called
    for more than one project per invocation (see cli.py's own `install`/
    `update` subcommands, which always take an explicit project name, and
    this project's own README for why that is a deliberate, non-optional
    design choice: explicit operator approval keeps deployment safe).

    updating an EXISTING checkout now builds/verifies the
    candidate itself, inside clone_or_pull's own staging clone, BEFORE
    ever promoting it into the real installation - see that function's
    own docstring. A brand-new clone has no previous installation to
    protect, so it still gets its separate run_build_script call here,
    exactly as before.

    An update that a PREVIOUS run started and never finished is finished or undone first - see recover_interrupted_promotions()."""
    if is_running_checkout(workspace_root / entry.name):
        return [InstallResult(False, coded("running_checkout", name=entry.name))]
    with workspace_lock(workspace_root):
        return _install_or_update_locked(entry, workspace_root, build=build, progress=progress)


def _install_or_update_locked(
    entry: ProjectEntry,
    workspace_root: Path,
    *,
    build: bool,
    progress: ProgressCallback | None,
) -> list[InstallResult]:
    recover_interrupted_promotions(workspace_root)
    was_existing_checkout = (workspace_root / entry.name / ".git").is_dir()
    before = installed_state(workspace_root / entry.name)
    leftovers_before = set(_orphan_staging(workspace_root, entry.name))
    try:
        results = [clone_or_pull(entry, workspace_root, verify_build=build, progress=progress)]
    except BaseException as exc:
        # An exception that escapes mid-flow must not strand its hidden
        # staging folder in the workspace.
        for stray in _orphan_staging(workspace_root, entry.name):
            if stray not in leftovers_before:
                _rmtree_best_effort(stray)
        # a run that was stopped (time limit, no git, full disk) is an attempt too
        record_attempt(
            workspace_root, project=entry.name, before=before, after=installed_state(workspace_root / entry.name),
            ok=False, message=str(exc) or type(exc).__name__,
        )
        raise
    if results[0].ok and build and not was_existing_checkout:
        try:
            built = run_build_script(entry, workspace_root, progress=progress)
        except InstallError as exc:
            # stopped by the time limit, or the program could not be started: the new folder goes like after a failed build
            built = InstallResult(False, exc.args[0] if exc.args else str(exc))
        if not built.ok and built.unavailable and accepts_unavailable_validation():
            _checkpoint(progress, "build", "cp_build_unavailable_accepted")
            built = InstallResult(True, built.message, built.output)
        results.append(built)
        if not built.ok:
            # a new installation whose build failed is not left behind as "installed": the checkout was made by this run, so it goes
            _rmtree_best_effort(workspace_root / entry.name)
        else:
            restore_tracked_changes(workspace_root / entry.name, progress=progress)
    elif results[0].ok and build:
        _checkpoint(progress, "build", "cp_build_already")
    elif results[0].ok:
        _checkpoint(progress, "build", "cp_build_skipped")
    results.extend([InstallResult(True, note) for result in results for note in result.notes])
    record_attempt(
        workspace_root,
        project=entry.name,
        before=before,
        after=installed_state(workspace_root / entry.name),
        ok=all(r.ok for r in results),
        message="; ".join(r.message for r in results),
    )
    if was_existing_checkout and all(r.ok for r in results):
        try:
            prune_backups(workspace_root, max(backups_to_keep(), 1), name=entry.name)  # the previous installation always survives an update
        except OSError:
            pass  # retention is housekeeping; it never turns a good update into a failure
    return results


def _command_output(result: subprocess.CompletedProcess[str]) -> str:
    """Return compact child evidence when a GUI captured it.

    The full command output remains available in the process result while the
    desktop surface keeps a bounded, readable activity trace instead of
    attempting to render an unbounded compiler log.
    """
    return "\n".join(part for part in (result.stdout, result.stderr) if part).strip()


# ---------------------------------------------------------------------------
# Kept previous installations: listing, retention, cleaning and restoring
# ---------------------------------------------------------------------------

#: How many previous installations of one project are kept after an update.
DEFAULT_BACKUPS_TO_KEEP = 2

_BACKUP_FOLDER = re.compile(r"^(?P<name>.+)\.backup-[0-9a-f]{8}$")
_STAGING_FOLDER = re.compile(r"^\.(?P<name>.+)\.(?:update|clone)-[0-9a-f]{32}$")


def backups_to_keep() -> int:
    """The retention count: the `backups_to_keep` setting when it is a whole
    number of at least zero, otherwise the default."""
    from .settings import load_settings

    value = load_settings().get("backups_to_keep")
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return DEFAULT_BACKUPS_TO_KEEP


def list_backups(workspace_root: Path, name: str | None = None) -> dict[str, list[Path]]:
    """Kept previous installations by project name, newest first."""
    found: dict[str, list[Path]] = {}
    if not workspace_root.is_dir():
        return found
    for folder in workspace_root.iterdir():
        match = _BACKUP_FOLDER.match(folder.name)
        if match is None or not folder.is_dir():
            continue
        if name is not None and match.group("name") != name:
            continue
        found.setdefault(match.group("name"), []).append(folder)

    def age(folder: Path) -> tuple[float, str]:
        try:
            return (folder.stat().st_mtime, folder.name)
        except OSError:
            return (0.0, folder.name)

    for folders in found.values():
        folders.sort(key=age, reverse=True)
    return found


def _orphan_staging(workspace_root: Path, name: str | None = None) -> list[Path]:
    """Hidden staging folders (`.NAME.update-...`, `.NAME.clone-...`)."""
    if not workspace_root.is_dir():
        return []
    found = []
    for folder in workspace_root.iterdir():
        match = _STAGING_FOLDER.match(folder.name)
        if match is not None and folder.is_dir() and (name is None or match.group("name") == name):
            found.append(folder)
    return sorted(found)


def prune_backups(
    workspace_root: Path,
    keep: int = DEFAULT_BACKUPS_TO_KEEP,
    *,
    name: str | None = None,
    dry_run: bool = False,
) -> list[Path]:
    """Removes every kept previous installation beyond the newest `keep` of
    each project (only that project when `name` is given). Returns the
    folders removed - or, with `dry_run`, the ones that would be."""
    removed: list[Path] = []
    for folders in list_backups(workspace_root, name).values():
        for folder in folders[max(keep, 0):]:
            if not dry_run:
                _rmtree_best_effort(folder)
                if folder.exists():
                    continue
            removed.append(folder)
    return removed


@dataclass
class CleanReport:
    backups: list[Path]
    staging: list[Path]


def clean_workspace(workspace_root: Path, *, keep: int = 0, dry_run: bool = False) -> CleanReport:
    """The "clean backups" operation: holds the workspace lock (so it can
    never run under another install), first heals any promotion that was
    interrupted, then removes old backups beyond `keep` per project and every
    hidden staging folder left behind by a run that died."""
    with workspace_lock(workspace_root):
        recover_interrupted_promotions(workspace_root)
        backups = prune_backups(workspace_root, keep, dry_run=dry_run)
        staging = _orphan_staging(workspace_root)
        if not dry_run:
            for folder in staging:
                _rmtree_best_effort(folder)
            staging = [folder for folder in staging if not folder.exists()]
        return CleanReport(backups, staging)


def restore_backup(name: str, workspace_root: Path, *, backup: str | None = None) -> InstallResult:
    """Puts a kept previous installation back in place, with the same
    guarantees as an update: the installation being replaced is itself kept
    (as a new backup, so the swap can be undone), nothing is deleted, and a
    failure between the two renames puts the original back."""
    try:
        with workspace_lock(workspace_root):
            return _restore_backup_locked(name, workspace_root, backup)
    except InstallError as exc:
        return InstallResult(False, exc.args[0] if exc.args else str(exc))


def _restore_backup_locked(name: str, workspace_root: Path, backup: str | None) -> InstallResult:
    path = workspace_root / name
    if is_running_checkout(path):
        return InstallResult(False, coded("running_checkout", name=name))
    recover_interrupted_promotions(workspace_root)
    available = list_backups(workspace_root, name).get(name, [])
    if backup is not None:
        available = [folder for folder in available if folder.name == backup]
    if not available:
        return InstallResult(False, coded("restore_none_named", name=name, backup=backup) if backup else coded("restore_none", name=name))
    chosen = available[0]
    manifest_file = chosen / "eh3d.project.json"
    try:
        restored = parse_manifest(manifest_file.read_text(encoding="utf-8"), expected_name=name)
    except (OSError, ValueError, ManifestValidationError) as exc:
        return InstallResult(False, coded("restore_unusable", folder=chosen.name, name=name, error=str(exc)))
    before = installed_state(path)
    set_aside: Path | None = None
    if path.exists():
        try:
            _carry_over_releases(path, chosen)
        except (OSError, ShutilError) as exc:
            return InstallResult(False, coded("restore_releases_kept", releases=str(path / "dist"), folder=chosen.name, error=str(exc), path=str(path)))
        set_aside = workspace_root / f"{name}.backup-{uuid4().hex[:8]}"
        try:
            rollback.begin(workspace_root, name, backup=set_aside.name, health_url=None)
            path.rename(set_aside)
        except OSError as exc:
            rollback.end(workspace_root, name)
            return InstallResult(False, coded("restore_set_aside", path=str(path), error=str(exc)))
        try:
            os.utime(set_aside, None)
        except OSError:
            pass
    try:
        chosen.rename(path)
    except OSError as exc:
        if set_aside is not None:
            try:
                set_aside.rename(path)
            except OSError:
                return InstallResult(False, coded("restore_both", path=str(path), folder=str(set_aside), error=str(exc)))
        rollback.end(workspace_root, name)
        return InstallResult(False, coded("restore_failed", folder=chosen.name, error=str(exc), path=str(path)))
    rollback.end(workspace_root, name)
    done = {"path": str(path), "version": restored.version, "folder": chosen.name}
    message = coded("restored", **done) if set_aside is None else coded("restored_kept", **done, kept=str(set_aside))
    record_attempt(
        workspace_root, project=name, before=before, after=installed_state(path), ok=True, message=message,
    )
    return InstallResult(True, message)


# ---------------------------------------------------------------------------
# What an update would change, before it is approved
# ---------------------------------------------------------------------------

#: Paths whose changes matter most before approving an update: what gets run.
_BUILD_PATHSPECS = ("build-test.*", "build*.sh", "build*.bat", "test.sh", "test.bat", "tools", "scripts")


def plan_install(entry: ProjectEntry, workspace_root: Path, missing_needed: list[ProjectEntry], *, build: bool = True) -> list[str]:
    """The lines that describe what installing `entry` would do. It reads nothing from the network and changes nothing."""
    policy = current_policy()
    lines = [f"Preview of the installation of {entry.name} into {workspace_root} (nothing is changed):"]
    for needed in missing_needed:
        lines.append(f"  - first install {needed.name}, which {entry.name} needs: clone {github_repo_url(needed)} into {workspace_root / needed.name}")
    lines.append(f"  - clone {github_repo_url(entry)} into {workspace_root / entry.name} (through a hidden staging folder, moved into place when the clone is accepted)")
    if policy.release_tags:
        lines.append("  - signatures: release, only the newest release tag signed with the release key is installed and anything else is refused (see `signature`)")
    else:
        lines.append(f"  - commit signatures: {'required, an unsigned commit is refused' if policy.required else 'not required, an unsigned commit is installed with a warning'} (see `signature`)")
    if policy.invalid:
        lines.append(f"  - WARNING: the signature setting {policy.invalid} is not recognised and is treated as require")
    lines.append("  - the manifest of the clone must be valid and name this project")
    if build:
        lines.append("  - run the build check of the project (its build-test script, or else its test script); if it fails the new folder is removed")
    else:
        lines.append("  - the build check is skipped (--no-build)")
    lines.append("Nothing was changed. Run the same command without --preview to install.")
    return lines


@dataclass
class UpdatePreview:
    commit: str
    author: str
    version: str
    installed_version: str
    #: "not required", "accepted" or the reason the policy refuses the commit.
    signature: str
    #: Changed files among the build and tool scripts the update would run.
    changed_scripts: list[str]
    diffstat: str


def preview_update(entry: ProjectEntry, workspace_root: Path) -> UpdatePreview:
    """Fetches the candidate commit and describes it - author, signature
    state and the build or tool scripts it changes - without modifying the
    checkout. Raises InstallError when it cannot."""
    path = workspace_root / entry.name
    if not (path / ".git").is_dir():
        raise InstallError(coded("not_git", path=str(path)))
    with workspace_lock(workspace_root):
        try:
            installed = _manifest_from_revision(path, "HEAD", entry)
        except ManifestValidationError as exc:
            raise InstallError(coded("installed_manifest_invalid", reason=str(exc))) from exc
        foreign = _foreign_origin(path, entry)
        if foreign is not None:
            raise InstallError(foreign)
        policy = current_policy()
        fetched = _fetch_candidate(path, policy, capture=True)
        if isinstance(fetched, InstallResult):
            raise InstallError(fetched.message)
        release = _release_or_refusal(None, path, policy)
        if isinstance(release, str):
            raise InstallError(coded("remote_refused_signature", reason=release))
        sha = release[1] if release is not None else fetched
        try:
            candidate = _manifest_from_revision(path, sha, entry)
        except ManifestValidationError as exc:
            raise InstallError(coded("remote_manifest_invalid", reason=str(exc))) from exc
        refusal = verify_revision(path, sha, policy) or _release_version_mismatch(release, candidate)
        if refusal:
            signature = refusal
        elif release is not None:
            signature = f"accepted: release {release[0]} is signed with the release key"
        elif policy.required:
            signature = "accepted"
        else:
            # the default mode installs it anyway, but the preview still tells whether the commit is signed
            unsigned = unsigned_reason(path, sha, policy)
            signature = "not required, and the commit is signed and trusted" if unsigned is None else f"not required, and the commit is not signed: {unsigned}"
        author = subprocess.run(
            ["git", "log", "-1", "--format=%an <%ae>", sha], cwd=str(path), check=False, capture_output=True, text=True, encoding="utf-8", errors="replace"
        ).stdout.strip()
        names = subprocess.run(
            ["git", "diff", "--name-only", f"HEAD..{sha}", "--", *_BUILD_PATHSPECS],
            cwd=str(path), check=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        ).stdout.split()
        stat_text = subprocess.run(
            ["git", "diff", "--stat", f"HEAD..{sha}", "--", *_BUILD_PATHSPECS],
            cwd=str(path), check=False, capture_output=True, text=True, encoding="utf-8", errors="replace",
        ).stdout.strip()
    return UpdatePreview(sha, author, candidate.version, installed.version, signature, names, stat_text)
