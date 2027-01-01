# =============================================================================
# EH3D-UPDATER - Binaries of the GitHub releases: release_download.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The source `releases`: the built packages of the GitHub releases of the suite.

A release is downloaded into a temporary folder in the shape the folder of releases has, and installed by `packages.py`, so the same checks apply: the
signed record `eh3d-release.json` and its `.sig`, the repository and version it names, the size and sha256 of every file and the signature of every
package. The record is downloaded and verified first, and only then the files it names; nothing without a valid signature is installed.

Only https addresses of GitHub are asked, redirects included, and the GitHub API is not used (no quota, no token). Standard library only."""
from __future__ import annotations

import http.client
import re
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import packages
from .install import InstallError, InstallResult, ProgressCallback
from .messages import coded
from .registry import GITHUB_OWNER
from .settings import load_settings

WEB_BASE = "https://github.com"
_HOSTS = ("github.com", "githubusercontent.com")
_ADDRESS = re.compile(r"^https://([^/:?#@]+)(?::443)?/")
_TAG = re.compile(r"/releases/tag/v([0-9]{1,9}(?:\.[0-9]{1,9}){2,3})/?$")
_SOCKET_TIMEOUT = 30
#: Seconds one file may take (setting `download_timeout_s`).
DEFAULT_DOWNLOAD_TIMEOUT = 1800.0
_MAX_FILE_BYTES = 2 * 1024 * 1024 * 1024


class _Missing(Exception):
    """GitHub answered 404."""


def allowed(address: str) -> bool:
    found = _ADDRESS.match(address or "")
    host = found.group(1).lower() if found else ""
    return any(host == name or host.endswith("." + name) for name in _HOSTS)


class _GitHubOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, address):   # noqa: ANN001, ANN201 - the signature of urllib
        if not allowed(address):
            raise OSError(f"redirected to an address that is not allowed: {address[:80]}")
        return super().redirect_request(request, fp, code, message, headers, address)


def open_url(address: str):   # noqa: ANN201 - a urllib response; the tests put their own in its place
    if not allowed(address):
        raise OSError(f"address not allowed: {address[:80]}")
    request = urllib.request.Request(address, headers={"User-Agent": "EH3D-UPDATER"})
    return urllib.request.build_opener(_GitHubOnly()).open(request, timeout=_SOCKET_TIMEOUT)   # noqa: S310 - checked above


def _timeout() -> float:
    value = load_settings().get("download_timeout_s")
    good = isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value <= 86400
    return float(value) if good else DEFAULT_DOWNLOAD_TIMEOUT


def _check_name(name: str) -> None:
    if not packages._REPOSITORY.match(name):
        raise InstallError(coded("rel_not_suite", name=name))


def latest_version(name: str) -> str | None:
    """The version of the latest release of `name`, or None when it has none. Read from the address GitHub sends `releases/latest` to."""
    _check_name(name)
    try:
        with open_url(f"{WEB_BASE}/{GITHUB_OWNER}/{name}/releases/latest") as reply:
            address = reply.geturl()
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise InstallError(coded("rel_download_failed", name=name, error=f"HTTP {error.code}")) from None
    except (OSError, http.client.HTTPException) as error:
        raise InstallError(coded("rel_download_failed", name=name, error=str(error)[:200] or type(error).__name__)) from None
    found = _TAG.search(address)
    return found.group(1) if found else None


def _download(address: str, target: Path, limit: int) -> None:
    """Writes at most `limit` bytes of `address` beside `target` and moves them into place when they are all there."""
    partial = target.with_name(target.name + ".part")
    end = time.monotonic() + _timeout()
    try:
        with open_url(address) as reply, open(partial, "wb") as out:
            size = 0
            while block := reply.read(1 << 20):
                size += len(block)
                if size > limit:
                    raise OSError(f"{target.name} is larger than it should be")
                if time.monotonic() > end:
                    raise OSError(f"{target.name} took too long")
                out.write(block)
            announced = getattr(reply, "headers", None)
            expected = announced.get("Content-Length") if announced is not None else None
            if expected and expected.isdigit() and size != int(expected):
                raise OSError(f"{target.name} arrived cut ({size} of {expected} bytes)")
    except urllib.error.HTTPError as error:
        partial.unlink(missing_ok=True)
        if error.code == 404:
            raise _Missing from None
        raise OSError(f"HTTP {error.code}") from None
    except http.client.HTTPException as error:
        # a reply cut in the middle or not HTTP at all: not an OSError by itself
        partial.unlink(missing_ok=True)
        raise OSError(f"{target.name}: the answer was cut or not understood ({type(error).__name__})") from None
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    partial.replace(target)


def fetch(name: str, version: str, root: Path, *, progress: ProgressCallback | None = None, arch: str | None = None) -> packages.Release:
    """Downloads the release `version` of `name` into `<root>/<name>/release-<version>/`: the signed record first and, once it verifies, its files."""
    _check_name(name)
    if not packages._VERSION.match(version):
        raise InstallError(coded("pkg_version_not_found", name=name, version=version, path=WEB_BASE))
    folder = root / name / f"release-{version}"
    folder.mkdir(parents=True, exist_ok=True)
    release = packages.Release(name, version, folder)
    base = f"{WEB_BASE}/{GITHUB_OWNER}/{name}/releases/download/v{version}"

    def get(file: str, limit: int, *, optional: bool = False) -> None:
        if progress is not None:
            progress("source", coded("cp_rel_download", file=file))
        try:
            _download(f"{base}/{file}", folder / file, limit)
        except _Missing:
            if optional:
                return
            code = "pkg_no_record" if file.startswith(packages.RECORD_FILE) else "pkg_file_missing"
            raise InstallError(coded(code, folder=base, file=f"{base}/{file}")) from None
        except OSError as error:
            raise InstallError(coded("rel_download_failed", name=name, error=str(error)[:200])) from None

    get(packages.RECORD_FILE, packages._MAX_RECORD_BYTES)
    get(packages.RECORD_SIG_FILE, packages._MAX_SIGNATURE_BYTES)
    with tempfile.TemporaryDirectory(prefix="eh3d-record-") as checked:
        files = packages.select_files(release, packages.read_record(release, Path(checked)), arch or packages.package_arch())
    for item in files:
        if item.size > _MAX_FILE_BYTES:
            raise InstallError(coded("pkg_bad_record", folder=base, reason="a file is too large"))
        get(item.name, item.size)
        get(f"{item.name}.sig", packages._MAX_SIGNATURE_BYTES, optional=True)
    return release


def install(
    name: str,
    target: Path | None = None,
    *,
    version: str | None = None,
    allow_downgrade: bool = False,
    reinstall: bool = False,
    progress: ProgressCallback | None = None,
) -> InstallResult:
    """Downloads the latest release of `name` (or `version`) and installs it as `packages.install` does. Never raises; the downloads are removed."""
    target = target if target is not None else packages.install_dir()
    before = packages._version_in_use(target, name)
    try:
        wanted = version or latest_version(name)
        if wanted is None:
            raise InstallError(coded("rel_no_release", name=name))
        current = packages.installed(target, name)
        if current is not None and not reinstall and packages._VERSION.match(wanted) and packages.version_key(wanted) == packages.version_key(current.version):
            return InstallResult(True, coded("pkg_up_to_date", name=name, version=current.version))
        if current is not None and packages._VERSION.match(wanted) and packages.version_key(wanted) < packages.version_key(current.version) and not (allow_downgrade and version):
            raise InstallError(coded("pkg_downgrade", name=name, candidate=wanted, installed=current.version))
        target.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".download-", dir=target, ignore_cleanup_errors=True) as folder:
            fetch(name, wanted, Path(folder), progress=progress)
            return packages.install(name, Path(folder), target, version=version, allow_downgrade=allow_downgrade, reinstall=reinstall, progress=progress)
    except InstallError as exc:
        result = InstallResult(False, exc.args[0] if exc.args else str(exc))
    except OSError as exc:
        result = InstallResult(False, coded("pkg_copy_failed", name=name, error=str(exc)))
    # only what never reached `packages.install` ends here, and that one writes its own line
    packages._note(target, name, before, result)
    return result


def check(name: str, version: str | None = None) -> tuple[str, list[packages.RecordFile]]:
    """The version that would be installed and its files, downloaded and verified in a temporary folder that is removed. Raises InstallError."""
    wanted = version or latest_version(name)
    if wanted is None:
        raise InstallError(coded("rel_no_release", name=name))
    with tempfile.TemporaryDirectory(prefix="eh3d-check-", ignore_cleanup_errors=True) as folder:
        release = fetch(name, wanted, Path(folder))
        return wanted, packages.check_release(release)


def overview(target: Path | None = None, names: list[str] | None = None) -> list[packages.PackageState]:
    """The installed programs (or `names`) against their latest release. Raises InstallError when GitHub cannot be asked."""
    target = target if target is not None else packages.install_dir()
    result = []
    for name in names if names is not None else packages.installed_names(target):
        current = packages.installed(target, name)
        result.append(packages.PackageState(name, current.version if current else None, latest_version(name)))
    return result
