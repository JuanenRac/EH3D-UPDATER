# =============================================================================
# EH3D-UPDATER - Install and update from packaged releases: packages.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Install and update from folders of packaged releases, with no GitHub and no network.

A *folder of releases* holds one folder per repository, in either of two shapes:

    <root>/<REPOSITORY>/dist/release-X.Y.Z/      the checkouts of a developer PC
    <root>/<REPOSITORY>/release-X.Y.Z/           a copy on a network share or on a server

A release folder is only used when it carries its signed record, `eh3d-release.json` with
`eh3d-release.json.sig`, made with the release key of EH3D. The record names the repository, the
version and every file with its size and sha256. Everything is copied into a private staging folder
first and checked there (record signature, size, sha256 and the `.sig` of every archive and firmware
image), so what is installed is exactly what was checked.

A project is installed in `<install folder>/<REPOSITORY>/<version>/`, and `eh3d-installed.json`
beside those folders says which one is in use. Earlier versions are kept. A release older than the
installed one is never installed unless it is asked for by number and the downgrade is allowed.

Settings (`~/.eh3d_updater_settings.json`), each with an environment variable that wins over it:

* `update_source` (`EH3D_UPDATER_UPDATE_SOURCE`): `packages` (the default), `releases` (the packages of
  the GitHub releases, with the same checks) or `github` (the git
  checkouts, from GitHub or from the mirror of `source_base_url`). When it is not set and a mirror is
  set, the git checkouts are used, as before.
* `packages_root` (`EH3D_UPDATER_PACKAGES_ROOT`): the folder of releases. By default the folder that
  holds this checkout.
* `packages_install_dir` (`EH3D_UPDATER_PACKAGES_DIR`): where the releases are installed. By default
  `~/EH3D-Apps`.
* `packages_arch` (`EH3D_UPDATER_PACKAGES_ARCH`): the packages to take, such as `linux-aarch64`. By
  default those of this computer.
* `packages_max_unpacked_mb`: the largest size one release may unpack to (4096 by default).
* `release_signers_file`: another allowed-signers file, when the release key changes.

Before a release takes the place of the version in use it is tried (rollback.py): one that does not start is kept in `<project>/.failed/` and the version in use stays.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from uuid import uuid4

from . import apk_certificate, rollback
from .evidence import record_attempt
from .install import InstallError, InstallResult, ProgressCallback, _folder_size, _is_link, _recreate_link, _shown, workspace_lock
from .messages import coded
from .project_manifest import MANIFEST_FILE, parse_manifest
from .registry import GITHUB_OWNER, ProjectEntry, entry_from_manifest
from .settings import load_settings
from .signature import RELEASE_ALLOWED_SIGNERS

SOURCE_PACKAGES = "packages"
SOURCE_GITHUB = "github"
#: The built packages of the GitHub releases (release_download.py): installed and checked as those of a folder.
SOURCE_RELEASES = "releases"
SOURCES = (SOURCE_PACKAGES, SOURCE_RELEASES, SOURCE_GITHUB)
#: Where a release that does not start is kept, inside the folder of its project.
FAILED_FOLDER = ".failed"

RECORD_FILE = "eh3d-release.json"
RECORD_SIG_FILE = RECORD_FILE + ".sig"
STATE_FILE = "eh3d-installed.json"
#: The identity and the namespace of the signatures of a release.
SIGNATURE_NAME = "eh3d-release"
DEFAULT_MAX_UNPACKED_MB = 4096
_MAX_RECORD_BYTES = 1_000_000
_MAX_SIGNATURE_BYTES = 20_000
_MAX_MEMBERS = 200_000

_RELEASE_FOLDER = re.compile(r"^release-([0-9]{1,9}(?:\.[0-9]{1,9}){2,3})$")
_VERSION = re.compile(r"^[0-9]{1,9}(?:\.[0-9]{1,9}){2,3}$")
_REPOSITORY = re.compile(r"^(?:EH3D-[A-Z0-9]+(?:-[A-Z0-9]+)*|ELECTRO-HOBBY-3D-UPDATER)$")
_FILE_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._+-]{0,199}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SYSTEM_ARCH = re.compile(r"^(?:linux|windows|macos)-")
_ARCHIVE_SUFFIXES = (".tar.gz", ".tgz", ".zip")


# -- settings ---------------------------------------------------------------

def _setting(env: str, key: str) -> str:
    value = os.environ.get(env) or load_settings().get(key)
    return value.strip() if isinstance(value, str) else ""


def update_source() -> str:
    """`packages` (the default), `releases` or `github`. A value that is none of the three is `packages`: nothing is then taken from the network."""
    chosen = _setting("EH3D_UPDATER_UPDATE_SOURCE", "update_source").lower()
    if chosen:
        return chosen if chosen in SOURCES else SOURCE_PACKAGES
    # a mirror that was set up for the git checkouts keeps being used
    return SOURCE_GITHUB if _setting("EH3D_UPDATER_SOURCE_BASE", "source_base_url") else SOURCE_PACKAGES


def source_locked_by_environment() -> bool:
    return bool(os.environ.get("EH3D_UPDATER_UPDATE_SOURCE", "").strip())


def packages_root() -> Path | None:
    """The folder of releases, or None when none is set and this program does not run from a checkout."""
    text = _setting("EH3D_UPDATER_PACKAGES_ROOT", "packages_root")
    if text:
        return Path(text).expanduser()
    checkout = Path(__file__).resolve().parents[2]
    if (checkout / MANIFEST_FILE).is_file():
        return checkout.parent
    return None


def install_dir() -> Path:
    text = _setting("EH3D_UPDATER_PACKAGES_DIR", "packages_install_dir")
    return Path(text).expanduser() if text else Path.home() / "EH3D-Apps"


def host_arch() -> str:
    """The architecture label of the packages of this computer, as the releases name it."""
    system = {"Windows": "windows", "Darwin": "macos"}.get(platform.system(), "linux")
    machine = platform.machine().lower()
    if machine in ("amd64", "x86_64", "x64"):
        cpu = "x86_64"
    elif machine in ("arm64", "aarch64"):
        cpu = "arm64" if system == "macos" else "aarch64"
    elif machine in ("x86", "i386", "i686"):
        cpu = "x86"
    elif machine.startswith("arm"):
        cpu = "armv7"
    else:
        cpu = machine or "unknown"
    return f"{system}-{cpu}"


def package_arch() -> str:
    return _setting("EH3D_UPDATER_PACKAGES_ARCH", "packages_arch").lower() or host_arch()


def _max_unpacked_bytes() -> int:
    value = load_settings().get("packages_max_unpacked_mb")
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 1_000_000:
        value = DEFAULT_MAX_UNPACKED_MB
    return value * 1024 * 1024


# -- finding releases -------------------------------------------------------

def version_key(version: str) -> tuple[int, int, int, int]:
    parts = [int(part) for part in version.split(".")]
    parts += [0] * (4 - len(parts))
    return tuple(parts)  # type: ignore[return-value]


@dataclass(frozen=True)
class Release:
    name: str
    version: str
    folder: Path


def releases_of(root: Path, name: str) -> list[Release]:
    """The releases of one repository under `root`, newest first. A version found in both shapes is taken from `dist`."""
    found: dict[tuple[int, int, int, int], Release] = {}
    for base in (root / name / "dist", root / name):
        try:
            children = list(base.iterdir())
        except OSError:
            continue
        for child in children:
            match = _RELEASE_FOLDER.match(child.name)
            if match and child.is_dir():
                found.setdefault(version_key(match.group(1)), Release(name, match.group(1), child))
    return [found[key] for key in sorted(found, reverse=True)]


def scan_releases(root: Path | None) -> dict[str, list[Release]]:
    """Every repository of the suite that has at least one release under `root`. Raises InstallError when the folder is not set or cannot be read."""
    if root is None:
        raise InstallError(coded("pkg_no_root"))
    try:
        children = sorted(root.iterdir(), key=lambda path: path.name)
    except OSError as exc:
        raise InstallError(coded("pkg_root_missing", path=str(root), error=str(exc))) from exc
    result: dict[str, list[Release]] = {}
    for child in children:
        if _REPOSITORY.match(child.name) and child.is_dir():
            releases = releases_of(root, child.name)
            if releases:
                result[child.name] = releases
    return result


def entry_for(root: Path | None, name: str) -> ProjectEntry:
    """The description of a project for the list: from its manifest when the folder of releases holds the checkout, else just its name."""
    if root is not None:
        try:
            return entry_from_manifest(parse_manifest((root / name / MANIFEST_FILE).read_text(encoding="utf-8"), expected_name=name))
        except (OSError, ValueError):
            pass
    return ProjectEntry(name=name, stack="package", version_file="", pattern="")


# -- what is installed ------------------------------------------------------

@dataclass(frozen=True)
class Installed:
    version: str
    folder: Path
    previous: tuple[str, ...]
    #: True when the state file did not read and this was worked out from the version folders
    rebuilt: bool = False


def installed(target: Path, name: str) -> Installed | None:
    """The version in use of `name` under the install folder, or None when there is no state file or the folder it names is gone. A state file that is there
    and does not read is not "not installed": it is worked out again from the version folders, so that nothing is installed over a newer version unnoticed."""
    project = target / name
    try:
        data = json.loads((project / STATE_FILE).read_text(encoding="utf-8"))
        version = data["version"]
        previous = data.get("previous", [])
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return _from_folders(project)
    if not isinstance(version, str) or not _VERSION.match(version):
        return _from_folders(project)
    if not (project / version).is_dir():
        return None
    kept = tuple(item for item in previous if isinstance(item, str) and _VERSION.match(item)) if isinstance(previous, list) else ()
    return Installed(version, project / version, kept)


def _from_folders(project: Path) -> Installed | None:
    """The highest version folder counts as the one in use and the others as kept."""
    try:
        found = sorted((child.name for child in project.iterdir() if _VERSION.match(child.name) and child.is_dir()), key=version_key)
    except OSError:
        return None
    if not found:
        return None
    return Installed(found[-1], project / found[-1], tuple(found[:-1]), rebuilt=True)


def installed_names(target: Path) -> list[str]:
    try:
        children = sorted(target.iterdir(), key=lambda path: path.name)
    except OSError:
        return []
    return [child.name for child in children if _REPOSITORY.match(child.name) and installed(target, child.name) is not None]


def _write_state(project: Path, version: str, previous: list[str]) -> None:
    # forced to disk before it takes the place of the old one: a power cut leaves one of the two, never an empty file
    rollback.write_json(project / STATE_FILE, {"format": 1, "name": project.name, "version": version, "previous": previous})


# -- checking a release -----------------------------------------------------

@dataclass(frozen=True)
class RecordFile:
    name: str
    arch: str
    size: int
    sha256: str


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_signature(path: Path, signature: Path, signers_file: str | None = None) -> bool:
    """Whether `signature` is a signature of `path` made with the release key (`ssh-keygen -Y verify`). Raises InstallError when ssh-keygen is not there."""
    program = shutil.which("ssh-keygen")
    if program is None:
        raise InstallError(coded("pkg_no_ssh_keygen"))
    with tempfile.TemporaryDirectory(prefix="eh3d-release-key-") as folder:
        signers = signers_file
        if signers is None:
            built_in = Path(folder) / "allowed_signers"
            built_in.write_text(RELEASE_ALLOWED_SIGNERS, encoding="utf-8")
            signers = str(built_in)
        elif not Path(signers).is_file():
            return False
        command = [program, "-Y", "verify", "-f", signers, "-I", SIGNATURE_NAME, "-n", SIGNATURE_NAME, "-s", str(signature)]
        try:
            # given through a pipe: the ssh-keygen of Windows reads a redirected file many times more slowly
            result = subprocess.run(command, input=path.read_bytes(), capture_output=True, timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, MemoryError, subprocess.TimeoutExpired):
            return False
    return result.returncode == 0


def _signers_file() -> str | None:
    value = load_settings().get("release_signers_file")
    return value if isinstance(value, str) and value else None


def _copy_limited(source: Path, destination: Path, limit: int) -> bool:
    """Copies at most `limit` bytes; False when the source is longer. The source may sit on a share that is slow or that changes under us."""
    copied = 0
    with open(source, "rb") as reader, open(destination, "xb") as writer:
        while True:
            block = reader.read(1 << 20)
            if not block:
                return True
            copied += len(block)
            if copied > limit:
                return False
            writer.write(block)


def read_record(release: Release, staging: Path) -> list[RecordFile]:
    """Copies the record of `release` and its signature into `staging`, checks the signature and gives the files it names. Raises InstallError."""
    folder = str(release.folder)
    record, signature = staging / RECORD_FILE, staging / RECORD_SIG_FILE
    if not (release.folder / RECORD_FILE).is_file() or not (release.folder / RECORD_SIG_FILE).is_file():
        raise InstallError(coded("pkg_no_record", folder=folder))
    if not _copy_limited(release.folder / RECORD_FILE, record, _MAX_RECORD_BYTES) or not _copy_limited(release.folder / RECORD_SIG_FILE, signature, _MAX_SIGNATURE_BYTES):
        raise InstallError(coded("pkg_bad_record", folder=folder, reason="too large"))
    if not verify_signature(record, signature, _signers_file()):
        raise InstallError(coded("pkg_bad_signature", file=str(release.folder / RECORD_FILE)))
    try:
        data = json.loads(record.read_text(encoding="utf-8"))
        kind, number, repository, version, entries = data["format"], data["format_version"], data["repository"], data["version"], data["files"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
        raise InstallError(coded("pkg_bad_record", folder=folder, reason=type(exc).__name__)) from exc
    if kind != SIGNATURE_NAME or number != 1:
        raise InstallError(coded("pkg_bad_record", folder=folder, reason="unknown format"))
    # one key signs the releases of every repository: a good signature alone does not say which program, or which version, it is
    expected = f"{GITHUB_OWNER}/{release.name} {release.version}"
    if f"{repository} {version}" != expected:
        raise InstallError(coded("pkg_record_mismatch", folder=folder, found=f"{repository} {version}", expected=expected))
    files: list[RecordFile] = []
    if not isinstance(entries, list) or not entries:
        raise InstallError(coded("pkg_bad_record", folder=folder, reason="no files"))
    for item in entries:
        try:
            entry = RecordFile(item["name"], item["arch"], item["size"], item["sha256"])
            valid = (
                isinstance(entry.name, str) and _FILE_NAME.match(entry.name) is not None
                and entry.name not in (RECORD_FILE, RECORD_SIG_FILE)
                and isinstance(entry.arch, str) and type(entry.size) is int and entry.size >= 0
                and isinstance(entry.sha256, str) and _SHA256.match(entry.sha256) is not None
            )
        except (KeyError, TypeError):
            valid = False
        if not valid or any(other.name.lower() == entry.name.lower() for other in files):
            raise InstallError(coded("pkg_bad_record", folder=folder, reason="a file entry is not valid"))
        files.append(entry)
    return files


def select_files(release: Release, files: list[RecordFile], arch: str) -> list[RecordFile]:
    """The files to install: the programs of this architecture and what is for any; a release with no program of any system (firmware, an app, sources) whole."""
    programs = [item for item in files if _SYSTEM_ARCH.match(item.arch)]
    if not programs:
        return list(files)
    mine = [item for item in programs if item.arch == arch]
    if not mine:
        raise InstallError(coded("pkg_no_arch", name=release.name, version=release.version, arch=arch))
    return mine + [item for item in files if item.arch == "any"]


def _needs_own_signature(name: str) -> bool:
    return name.endswith(_ARCHIVE_SUFFIXES) or name.endswith(".bin")


def fetch_file(release: Release, item: RecordFile, staging: Path) -> Path:
    """Copies one file of the record into `staging` and checks its size, its sha256 and its own signature. Raises InstallError."""
    source = release.folder / item.name
    if not source.is_file():
        raise InstallError(coded("pkg_file_missing", file=str(source)))
    copy = staging / item.name
    if not _copy_limited(source, copy, item.size) or copy.stat().st_size != item.size or sha256_of(copy) != item.sha256:
        raise InstallError(coded("pkg_file_mismatch", file=str(source)))
    signature = release.folder / f"{item.name}.sig"
    if signature.is_file():
        copied = staging / f"{item.name}.sig"
        if not _copy_limited(signature, copied, _MAX_SIGNATURE_BYTES) or not verify_signature(copy, copied, _signers_file()):
            raise InstallError(coded("pkg_bad_signature", file=str(source)))
    elif _needs_own_signature(item.name):
        raise InstallError(coded("pkg_file_missing", file=str(signature)))
    if item.name.lower().endswith(".apk"):
        found = apk_certificate.problem(copy)
        if found is not None:
            raise InstallError(coded("pkg_apk_certificate", file=str(source), found=found))
    return copy


# -- unpacking --------------------------------------------------------------

def _safe_member(name: str) -> PurePosixPath | None:
    """The relative path of an archive member, or None for the folder itself. Raises ValueError for a name that would leave the folder."""
    text = name.replace("\\", "/")
    if text.startswith("/") or "\0" in text:
        raise ValueError(f"absolute name {name!r}")
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if any(part == ".." or ":" in part for part in parts):
        raise ValueError(f"name that leaves the folder {name!r}")
    return PurePosixPath(*parts) if parts else None


class _Budget:
    def __init__(self, limit: int) -> None:
        self.left = limit
        self.members = 0

    def member(self) -> None:
        self.members += 1
        if self.members > _MAX_MEMBERS:
            raise ValueError("too many files")

    def write(self, reader, destination: Path) -> None:  # noqa: ANN001 - a binary file object
        destination.parent.mkdir(parents=True, exist_ok=True)
        with open(destination, "xb") as writer:
            while True:
                block = reader.read(1 << 20)
                if not block:
                    return
                self.left -= len(block)
                if self.left < 0:
                    raise ValueError("it unpacks to more than the limit packages_max_unpacked_mb")
                writer.write(block)


def unpack(archive: Path, destination: Path, budget: _Budget | None = None) -> None:
    """Unpacks a zip or tar.gz into `destination`: no link, no name that leaves the folder, nothing written over, no more bytes than the limit."""
    budget = budget or _Budget(_max_unpacked_bytes())
    try:
        if archive.name.endswith(".zip"):
            with zipfile.ZipFile(archive) as bundle:
                for info in bundle.infolist():
                    budget.member()
                    relative = _safe_member(info.filename)
                    if relative is None:
                        continue
                    mode = info.external_attr >> 16
                    if stat.S_ISLNK(mode):
                        raise ValueError(f"link {info.filename!r}")
                    if info.is_dir():
                        (destination / relative).mkdir(parents=True, exist_ok=True)
                        continue
                    with bundle.open(info) as reader:
                        budget.write(reader, destination / relative)
                    if mode & 0o111 and os.name != "nt":
                        os.chmod(destination / relative, 0o755)
        else:
            with tarfile.open(archive, "r:gz") as bundle:
                for member in bundle:
                    budget.member()
                    relative = _safe_member(member.name)
                    if relative is None:
                        continue
                    if member.isdir():
                        (destination / relative).mkdir(parents=True, exist_ok=True)
                        continue
                    if not member.isfile():
                        raise ValueError(f"link or special file {member.name!r}")
                    reader = bundle.extractfile(member)
                    if reader is None:
                        raise ValueError(f"unreadable {member.name!r}")
                    with reader:
                        budget.write(reader, destination / relative)
                    if member.mode & 0o111 and os.name != "nt":
                        os.chmod(destination / relative, 0o755)
    except (ValueError, OSError, zipfile.BadZipFile, tarfile.TarError, EOFError, RuntimeError, NotImplementedError) as exc:
        raise InstallError(coded("pkg_unsafe_archive", file=archive.name, reason=str(exc))) from exc


def _one_of_each(names: list[str]) -> list[str]:
    """Of two archives that differ only in their format (sources as zip and as tar.gz), only the one that suits this system is unpacked."""
    preferred = ".zip" if os.name == "nt" else ".tar.gz"
    chosen: dict[str, str] = {}
    for name in sorted(names):
        suffix = next(item for item in _ARCHIVE_SUFFIXES if name.endswith(item))
        stem = name[: -len(suffix)]
        if stem not in chosen or suffix == preferred:
            chosen[stem] = name
    return sorted(chosen.values())


# -- the operations ---------------------------------------------------------

def _checkpoint(progress: ProgressCallback | None, phase: str, code: str, **params: object) -> None:
    if progress is not None:
        progress(phase, coded(code, **params))


def find_release(root: Path | None, name: str, version: str | None = None) -> Release:
    """The release `version` of `name`, or its newest one. Raises InstallError."""
    releases = scan_releases(root).get(name, [])
    if not releases:
        raise InstallError(coded("pkg_no_release", name=name, path=str(root)))
    if version is None:
        return releases[0]
    for release in releases:
        if _VERSION.match(version) and version_key(release.version) == version_key(version):
            return release
    raise InstallError(coded("pkg_version_not_found", name=name, version=version, path=str(root)))


def check_release(release: Release, arch: str | None = None) -> list[RecordFile]:
    """Copies and checks everything that would be installed, in a temporary folder that is removed. Changes nothing."""
    with tempfile.TemporaryDirectory(prefix="eh3d-check-") as folder:
        files = select_files(release, read_record(release, Path(folder)), arch or package_arch())
        for item in files:
            fetch_file(release, item, Path(folder))
    return files


def install(
    name: str,
    root: Path | None = None,
    target: Path | None = None,
    *,
    version: str | None = None,
    allow_downgrade: bool = False,
    reinstall: bool = False,
    progress: ProgressCallback | None = None,
) -> InstallResult:
    """Installs the newest release of `name` (or `version`) into the install folder. Never raises: a failure is a result, and what was installed stays in use.
    `reinstall` puts the version in use in place again from its release; the damaged copy is set aside, never deleted."""
    root = root if root is not None else packages_root()
    target = target if target is not None else install_dir()
    before = _version_in_use(target, name)
    try:
        result = _install(name, root, target, version, allow_downgrade, reinstall, progress)
    except InstallError as exc:
        result = InstallResult(False, exc.args[0] if exc.args else str(exc))
    except OSError as exc:
        result = InstallResult(False, coded("pkg_copy_failed", name=name, error=str(exc)))
    _note(target, name, before, result)
    return result


def _version_in_use(target: Path, name: str) -> str | None:
    current = installed(target, name)
    return current.version if current else None


def _note(target: Path, name: str, before: str | None, result: InstallResult) -> None:
    """One line of the evidence log (evidence.py) of the install folder for an install or a restore that changed something or
    failed. A first attempt that fails makes the install folder to hold its line, and writing never raises."""
    after = _version_in_use(target, name)
    if result.ok and (before == after or not target.is_dir()):
        return
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError:
        return
    record_attempt(target, project=name, before={"version": before}, after={"version": after}, ok=result.ok, message=result.message)


def _install(name: str, root: Path | None, target: Path, version: str | None, allow_downgrade: bool, reinstall: bool, progress: ProgressCallback | None) -> InstallResult:
    _checkpoint(progress, "preflight", "cp_pkg_find", path=str(root))
    release = find_release(root, name, version)
    project = target / name
    if (project / ".git").exists() or (target / ".git").exists():
        raise InstallError(coded("pkg_target_is_checkout", path=str(project)))
    with workspace_lock(target):
        _heal_set_aside(project)
        _drop_leftovers(target, project)
        current = installed(target, name)
        if current is not None:
            if version_key(release.version) == version_key(current.version) and not reinstall:
                notes = []
                if current.rebuilt:
                    _write_state(project, current.version, list(current.previous))
                    notes.append(coded("pkg_state_rebuilt", name=name, version=current.version))
                return InstallResult(True, coded("pkg_up_to_date", name=name, version=current.version), notes=notes)
            if version_key(release.version) < version_key(current.version) and not (allow_downgrade and version is not None):
                raise InstallError(coded("pkg_downgrade", name=name, candidate=release.version, installed=current.version))
        project.mkdir(parents=True, exist_ok=True)
        staging = project / f".staging-{uuid4().hex[:8]}"
        download, content = staging / "download", staging / "content"
        try:
            download.mkdir(parents=True)
            content.mkdir()
            _checkpoint(progress, "source", "cp_pkg_copy", folder=str(release.folder))
            files = select_files(release, read_record(release, download), package_arch())
            _checkpoint(progress, "validation", "cp_pkg_record", name=name, version=release.version)
            # the download, what it unpacks to and what is carried over from the version in use
            needed = 3 * sum(item.size for item in files) + (_folder_size(current.folder) if current else 0)
            free = shutil.disk_usage(project).free
            if free < needed:
                raise InstallError(coded("disk_space", path=str(target), need=needed // (1024 * 1024) + 1, free=free // (1024 * 1024)))
            for item in files:
                fetch_file(release, item, download)
                _checkpoint(progress, "validation", "cp_pkg_file", file=item.name)
            budget = _Budget(_max_unpacked_bytes())
            archives = [item.name for item in files if item.name.endswith(_ARCHIVE_SUFFIXES)]
            for archive in _one_of_each(archives):
                _checkpoint(progress, "build", "cp_pkg_unpack", file=archive)
                unpack(download / archive, content, budget)
            for item in files:
                if item.name not in archives:
                    if (content / item.name).exists():
                        raise InstallError(coded("pkg_unsafe_archive", file=item.name, reason="an archive holds a file of the same name"))
                    shutil.move(str(download / item.name), str(content / item.name))
            for kept in (RECORD_FILE, RECORD_SIG_FILE):
                shutil.copyfile(download / kept, content / kept)
            # what the release brings, written down before it is ever started: what differs later is the person's
            shipped = _file_marks(content)
            (content / FILES_LIST).write_text(json.dumps(shipped, indent=0) + "\n", encoding="utf-8")
            _try_start(name, release.version, content, current, progress)
            notes: list = []
            if current is not None and current.rebuilt:
                notes.append(coded("pkg_state_rebuilt", name=name, version=current.version))
            if current is not None:
                # when the same version is put in place again, a file of the release that differs is the damage: only what was added is carried over
                repairing = current.version == release.version
                carried, left = _carry_user_files(current.folder, content, shipped, added_only=repairing)
                if carried:
                    notes.append(coded("pkg_carried", old=current.version, version=release.version, files=_shown(carried)))
                if left:
                    notes.append(coded("pkg_left", version=release.version, folder=str(current.folder), files=_shown(left)))
            destination = project / release.version
            aside = None
            if destination.exists():
                # an earlier copy of the same version (after going back and forth) is set aside, never deleted
                aside = project / f"{release.version}.old-{uuid4().hex[:8]}"
                destination.rename(aside)
                # what was written while that copy was in use stays in it: say so
                changed = [] if current is not None and current.version == release.version else _user_files(aside)
                if changed:
                    notes.append(coded("pkg_left", version=release.version, folder=str(aside), files=_shown(changed)))
            try:
                content.rename(destination)
            except OSError:
                # the new copy did not take its place: the earlier one goes back, so it can still be restored
                if aside is not None:
                    aside.rename(destination)
                raise
            previous = [item for item in (current.previous if current else ()) if item != release.version]
            if current is not None and current.version != release.version:
                previous = [item for item in previous if item != current.version] + [current.version]
            _write_state(project, release.version, previous)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
            if current is None:
                # a refused first installation leaves no empty folder behind (rmdir only removes an empty one)
                try:
                    project.rmdir()
                except OSError:
                    pass
    return InstallResult(True, coded("pkg_installed", name=name, version=release.version, path=str(destination)), notes=notes)


#: The list, kept in each installed version, of what its release brought: name and content of every file.
FILES_LIST = ".eh3d-files.json"


def _file_marks(folder: Path) -> dict[str, str]:
    """Every file and link of an installed version, with its SHA-256 or where it leads."""
    marks: dict[str, str] = {}
    for parent, folders, files in os.walk(folder):
        for child in list(folders):
            path = Path(parent) / child
            if _is_link(path):
                folders.remove(child)
                marks[path.relative_to(folder).as_posix()] = "link:" + os.readlink(path)
            elif child == "__pycache__":
                folders.remove(child)
        for child in files:
            path = Path(parent) / child
            relative = path.relative_to(folder).as_posix()
            if relative != FILES_LIST:
                marks[relative] = "link:" + os.readlink(path) if _is_link(path) else sha256_of(path)
    return marks


def _shipped_marks(folder: Path) -> dict[str, str] | None:
    """The list written at installation, or None for a version installed before it was written."""
    try:
        data = json.loads((folder / FILES_LIST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def verify_installed(target: Path, name: str) -> tuple[Installed, list[str], list[str]]:
    """The version in use of `name` against the list of what its release brought: the files that are missing and those that differ. Changes nothing.
    Raises InstallError when it is not installed or was installed without the list."""
    current = installed(target, name)
    if current is None:
        raise InstallError(coded("pkg_verify_not_installed", name=name))
    shipped = _shipped_marks(current.folder)
    if shipped is None:
        raise InstallError(coded("pkg_verify_no_list", name=name, version=current.version))
    found = _file_marks(current.folder)
    missing = sorted(item for item in shipped if item not in found)
    changed = sorted(item for item, mark in shipped.items() if item in found and found[item] != mark)
    return current, missing, changed


def _user_files(folder: Path) -> list[str]:
    """The files of an installed version that were added or changed since it was installed."""
    shipped = _shipped_marks(folder)
    if shipped is None:
        return []
    return sorted(name for name, mark in _file_marks(folder).items() if shipped.get(name) != mark)


def _carry_user_files(old: Path, new: Path, shipped_now: dict[str, str], *, added_only: bool = False) -> tuple[list[str], list[str]]:
    """Copies into `new` what the person (or the program) added or changed in `old`, without replacing anything the new release
    changed itself. Returns the names copied and the names left behind. `old` is only read."""
    before = _shipped_marks(old)
    carried: list[str] = []
    left: list[str] = []
    for name, mark in sorted(_file_marks(old).items()):
        if name in (RECORD_FILE, RECORD_SIG_FILE):
            continue
        if before is None:
            # no list to compare with: nothing is guessed, what the new version does not have is only named
            if name not in shipped_now:
                left.append(name)
            continue
        if before.get(name) == mark or shipped_now.get(name) == mark:
            continue
        if added_only and name in shipped_now:
            left.append(name)
            continue
        destination = new / name
        replaces_nothing = name not in shipped_now and not os.path.lexists(destination)
        replaces_the_same_default = name in shipped_now and shipped_now[name] == before.get(name)
        if not (replaces_nothing or replaces_the_same_default):
            left.append(name)
            continue
        if mark.startswith("link:"):
            _recreate_link(old / name, destination)
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(old / name, destination)
        carried.append(name)
    return carried, left


def _heal_set_aside(project: Path) -> None:
    """A run cut between setting a kept copy aside and putting the new one in its place left that version without its folder: it gets it back."""
    try:
        aside = sorted(project.glob("*.old-*"))
    except OSError:
        return
    for folder in aside:
        version = folder.name.split(".old-")[0]
        if _VERSION.match(version) and folder.is_dir() and not (project / version).exists():
            try:
                folder.rename(project / version)
            except OSError:
                pass


#: A download folder older than this belongs to a run that was cut: no download lasts that long.
_ABANDONED_DOWNLOAD_S = 2 * 86400


def _drop_leftovers(target: Path, project: Path) -> None:
    """What a run that was cut left behind. Called with the lock held, so no `.staging-*` is in use; a download is made before the lock is taken, so only an
    old one is removed."""
    for folder in project.glob(".staging-*"):
        shutil.rmtree(folder, ignore_errors=True)
    for folder in target.glob(".download-*"):
        try:
            abandoned = time.time() - folder.stat().st_mtime > _ABANDONED_DOWNLOAD_S
        except OSError:
            continue
        if abandoned:
            shutil.rmtree(folder, ignore_errors=True)


def _try_start(name: str, version: str, content: Path, current: Installed | None, progress: ProgressCallback | None) -> None:
    """Tries the unpacked release before it takes any place. One that does not start is kept aside and the version in use is left as it is."""
    if package_arch() != host_arch():
        _checkpoint(progress, "validation", "cp_pkg_start_none", name=name)
        return
    found = rollback.check_release_folder(name, version, content, current.folder if current else None)
    if found.program is None:
        _checkpoint(progress, "validation", "cp_pkg_start_none", name=name)
        return
    _checkpoint(progress, "validation", "cp_pkg_start", program=found.program)
    if found.problem is None:
        return
    holder = content.parent.parent / FAILED_FOLDER
    holder.mkdir(exist_ok=True)
    kept = holder / f"{version}-{uuid4().hex[:8]}"
    content.rename(kept)
    if current is None:
        raise InstallError(coded("pkg_start_failed_first", name=name, version=version, reason=found.problem, failed=str(kept)))
    raise InstallError(coded("pkg_start_failed", name=name, version=version, reason=found.problem, failed=str(kept), installed=current.version))


def restore(name: str, target: Path | None = None, *, version: str | None = None) -> InstallResult:
    """Puts an earlier installed version back in use (the last one, or `version`). Asking for it is the permission to go back; the one in use is kept."""
    target = target if target is not None else install_dir()
    before = _version_in_use(target, name)
    result = _restore(name, target, version)
    _note(target, name, before, result)
    return result


def _restore(name: str, target: Path, version: str | None) -> InstallResult:
    try:
        with workspace_lock(target):
            current = installed(target, name)
            kept = [item for item in (current.previous if current else ()) if (target / name / item).is_dir()]
            wanted = version if version is not None else (kept[-1] if kept else None)
            if current is None or wanted not in kept:
                return InstallResult(False, coded("pkg_no_previous", name=name))
            previous = [item for item in current.previous if item not in (wanted, current.version)] + [current.version]
            _write_state(target / name, wanted, previous)
    except InstallError as exc:
        return InstallResult(False, exc.args[0] if exc.args else str(exc))
    except OSError as exc:
        return InstallResult(False, coded("pkg_copy_failed", name=name, error=str(exc)))
    return InstallResult(True, coded("pkg_restored", name=name, version=wanted, path=str(target / name / wanted)))


@dataclass(frozen=True)
class PackageState:
    name: str
    installed: str | None
    available: str | None

    @property
    def state(self) -> str:
        """`not-installed`, `outdated`, `up-to-date`, `ahead` (installed is newer than any release found) or `no-release`."""
        if self.installed is None:
            return "not-installed"
        if self.available is None:
            return "no-release"
        if version_key(self.installed) < version_key(self.available):
            return "outdated"
        if version_key(self.installed) > version_key(self.available):
            return "ahead"
        return "up-to-date"


def overview(root: Path | None = None, target: Path | None = None) -> list[PackageState]:
    """What there is and what is installed. Reads only folder names and state files: the signatures are checked when something is installed."""
    root = root if root is not None else packages_root()
    target = target if target is not None else install_dir()
    available = scan_releases(root)
    names = sorted(set(available) | set(installed_names(target)))
    result = []
    for name in names:
        current = installed(target, name)
        newest = available.get(name)
        result.append(PackageState(name, current.version if current else None, newest[0].version if newest else None))
    return result
