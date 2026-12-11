# =============================================================================
# EH3D-UPDATER - Command line over the packaged releases: packages_cli.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""What `status`, `check`, `install`, `update` and `restore-backup` do when the source is the folder of releases, and the `source` command."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import packages, profiles
from .install import InstallError
from .notify import send_notification
from .settings import save_settings

EXIT_UPDATES_AVAILABLE = 10

_LABELS = {
    "not-installed": "not installed",
    "outdated": "OUTDATED",
    "up-to-date": "up to date",
    "ahead": "ahead of the releases",
    "no-release": "installed, no release found",
}


def _target(args: argparse.Namespace) -> Path:
    workspace = getattr(args, "workspace", None)
    return Path(workspace).resolve() if workspace else packages.install_dir()


def _states(args: argparse.Namespace) -> list[packages.PackageState] | None:
    """The list, cut down to the station profile; None after printing why it cannot be made."""
    try:
        profile = profiles.load_profile(getattr(args, "profile", None))
        found = packages.overview(packages.packages_root(), _target(args))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return None
    except InstallError as exc:
        print(f"FAIL {exc.args[0] if exc.args else exc}", file=sys.stderr)
        return None
    return [item for item in found if profile is None or profile.allows(item.name)]


def status(args: argparse.Namespace) -> int:
    found = _states(args)
    if found is None:
        return 1
    outdated = sum(1 for item in found if item.state == "outdated")
    installed_count = sum(1 for item in found if item.installed)
    if args.json:
        print(json.dumps({
            "source": packages.SOURCE_PACKAGES,
            "packages_root": str(packages.packages_root()),
            "install_dir": str(_target(args)),
            "projects": [{"name": item.name, "installed_version": item.installed, "release_version": item.available, "state": item.state} for item in found],
            "installed_count": installed_count,
            "outdated_count": outdated,
            "total": len(found),
        }, indent=2))
        return 0
    print(f"Source: folder of releases {packages.packages_root()} (no GitHub; `source` shows how to change it)")
    print(f"Install folder: {_target(args)}")
    print(f"Packages: {packages.package_arch()}")
    width = max((len(item.name) for item in found), default=7) + 2
    header = f"{'PROJECT':<{width}}{'INSTALLED':<12}{'RELEASE':<12}STATE"
    print(header)
    print("-" * len(header))
    for item in found:
        print(f"{item.name:<{width}}{item.installed or '-':<12}{item.available or '-':<12}{_LABELS[item.state]}")
    print()
    print(f"{installed_count}/{len(found)} installed, {outdated} outdated")
    if outdated:
        print("Run `eh3d-updater --cli update <project>` to update one by hand - never automatic.")
    return 0


def check(args: argparse.Namespace) -> int:
    found = _states(args)
    if found is None:
        return 1
    pending = [f"{item.name} {item.installed} -> {item.available}" for item in found if item.state == "outdated"]
    if not pending:
        if not args.quiet:
            print("Everything checked is up to date.")
        return 0
    print("Updates available (nothing was changed):")
    for item in pending:
        print(f"  {item}")
    if args.notify:
        shown = send_notification("EH3D updates available", "; ".join(pending[:5]) + (f" (+{len(pending) - 5} more)" if len(pending) > 5 else ""))
        if not shown:
            print("(no desktop notification could be shown on this system)", file=sys.stderr)
    return EXIT_UPDATES_AVAILABLE


def install_or_update(args: argparse.Namespace, *, expect_installed: bool) -> int:
    target = _target(args)
    try:
        profile = profiles.load_profile(getattr(args, "profile", None))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if profile is not None and not profile.allows(args.project):
        print(f"{args.project} is not part of the {profile.name!r} profile.", file=sys.stderr)
        return 1
    current = packages.installed(target, args.project)
    if expect_installed and current is None:
        print(f"{args.project} isn't installed yet in {target} - use `install`, not `update`, the first time.", file=sys.stderr)
        return 1
    if not expect_installed and current is not None:
        print(f"{args.project} {current.version} is already installed in {current.folder} - use `update`, not `install`.", file=sys.stderr)
        return 1
    if getattr(args, "allow_downgrade", False) and not args.version:
        print("--allow-downgrade needs --version: going back is only done to a version asked for by number.", file=sys.stderr)
        return 1
    if getattr(args, "preview", False):
        try:
            release = packages.find_release(packages.packages_root(), args.project, args.version)
            files = packages.check_release(release)
        except (InstallError, OSError) as exc:
            print(f"FAIL {exc.args[0] if exc.args else exc}", file=sys.stderr)
            return 1
        print(f"Release:    {release.folder}")
        print(f"Version:    {current.version if current else '-'} -> {release.version}")
        print("Signature:  the signed record and every file below verify with the release key")
        for item in files:
            print(f"  {item.sha256}  {item.name}  {item.size} bytes")
        print("Nothing was changed. Run the same command without --preview to apply it.")
        return 0
    result = packages.install(
        args.project,
        packages.packages_root(),
        target,
        version=args.version,
        allow_downgrade=getattr(args, "allow_downgrade", False),
        progress=lambda _phase, message: print(f"  {message}"),
    )
    print(("OK  " if result.ok else "FAIL ") + result.message)
    return 0 if result.ok else 1


def restore_backup(args: argparse.Namespace) -> int:
    target = _target(args)
    current = packages.installed(target, args.project)
    if args.list:
        for version in reversed(current.previous if current else ()):
            print(version)
        return 0
    result = packages.restore(args.project, target, version=args.backup)
    print(("OK  " if result.ok else "FAIL ") + result.message)
    return 0 if result.ok else 1


def source(args: argparse.Namespace) -> int:
    """Shows where the updates come from and, with an option, saves another choice in the settings file."""
    changes: dict[str, str] = {}
    if args.set:
        if packages.source_locked_by_environment():
            print("EH3D_UPDATER_UPDATE_SOURCE is set and wins over the saved choice: unset it first, nothing was saved.", file=sys.stderr)
            return 1
        changes["update_source"] = args.set
    for value, key in ((args.packages_root, "packages_root"), (args.install_dir, "packages_install_dir")):
        if value is not None:
            changes[key] = str(Path(value).expanduser().resolve()) if value else ""
    if args.packages_root and not Path(changes["packages_root"]).is_dir():
        print(f"{changes['packages_root']} is not a folder: nothing was saved.", file=sys.stderr)
        return 1
    if changes:
        save_settings(**changes)
        print("Saved.")
    if packages.update_source() == packages.SOURCE_PACKAGES:
        print("Source: packages (the signed releases of a folder; no GitHub and no network).")
        print(f"Folder of releases: {packages.packages_root() or '(not set: give --packages-root)'}")
        print(f"Install folder:     {packages.install_dir()}")
        print(f"Packages:           {packages.package_arch()}")
        print("`source --set github` goes back to the git checkouts of GitHub (or of the mirror of source_base_url).")
    else:
        print("Source: github (git checkouts, from GitHub or from the mirror of source_base_url).")
        print("`source --set packages` installs the signed releases of a folder, with no GitHub.")
    return 0
