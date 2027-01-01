# =============================================================================
# EH3D-UPDATER - Command line over the packaged releases: packages_cli.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""What `status`, `check`, `install`, `update` and `restore-backup` do when the source is the folder of releases, and the `source` command."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import packages, profiles, release_download
from .install import InstallError
from .notify import send_notification
from .settings import save_settings

EXIT_UPDATES_AVAILABLE = 10
#: `check` found no update but could not compare at least one program.
EXIT_NOT_CHECKED = 11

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


def _releases() -> bool:
    """The source is the GitHub releases, not a folder."""
    return packages.update_source() == packages.SOURCE_RELEASES


def _states(args: argparse.Namespace) -> list[packages.PackageState] | None:
    """The list, cut down to the station profile; None after printing why it cannot be made."""
    try:
        profile = profiles.load_profile(getattr(args, "profile", None))
        found = release_download.overview(_target(args)) if _releases() else packages.overview(packages.packages_root(), _target(args))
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
            "source": packages.update_source(),
            "packages_root": None if _releases() else str(packages.packages_root()),
            "install_dir": str(_target(args)),
            "projects": [{"name": item.name, "installed_version": item.installed, "release_version": item.available, "state": item.state} for item in found],
            "installed_count": installed_count,
            "outdated_count": outdated,
            "total": len(found),
        }, indent=2))
        return 0
    if _releases():
        print("Source: the signed packages of the GitHub releases (`source` shows how to change it). Only installed programs are listed.")
    else:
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
    if not found and not _releases():
        print("There is no release in that folder. `source --set releases` takes the same signed packages from the GitHub releases.")
    if outdated:
        print("Run `eh3d-updater --cli update <project>` to update one by hand - never automatic.")
    return 0


def say_unchecked(unchecked: list[str]) -> None:
    """The programs `check` could not compare, on the error output (also with --quiet)."""
    if not unchecked:
        return
    print("Not checked (it is not known whether they are up to date):", file=sys.stderr)
    for item in unchecked:
        print(f"  {item}", file=sys.stderr)


def _damaged(target: Path, seen: set[str]) -> list[str]:
    """Folders that have a state file which cannot be read."""
    try:
        folders = sorted(target.iterdir())
    except OSError:
        return []
    return [folder.name for folder in folders if folder.name not in seen and (folder / packages.STATE_FILE).exists() and packages.installed(target, folder.name) is None]


def check(args: argparse.Namespace) -> int:
    found = _states(args)
    if found is None:
        return 1
    pending = [f"{item.name} {item.installed} -> {item.available}" for item in found if item.state == "outdated"]
    unchecked = [f"{item.name} (installed, no release found)" for item in found if item.state == "no-release"]
    unchecked += [f"{name} (its state file cannot be read)" for name in _damaged(_target(args), {item.name for item in found if item.installed})]
    say_unchecked(unchecked)
    if not pending:
        if unchecked:
            return EXIT_NOT_CHECKED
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


def confirm(args: argparse.Namespace, verb: str, what: str) -> bool:
    """Asks before anything is changed. Without a terminal nobody can answer, so `--yes` (or EH3D_UPDATER_ASSUME_YES=1) has to say it."""
    if getattr(args, "yes", False) or os.environ.get("EH3D_UPDATER_ASSUME_YES") == "1":
        return True
    if sys.stdin is None or not sys.stdin.isatty():
        print(f"Nothing was changed: {verb.lower()} asks first and there is no terminal to answer it. Add --yes to go on without asking.", file=sys.stderr)
        return False
    try:
        answer = input(f"{verb} {what}? [y/N] ")
    except EOFError:
        answer = ""
    if answer.strip().lower() in ("y", "yes"):
        return True
    print("Nothing was changed.", file=sys.stderr)
    return False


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
            if _releases():
                version, files = release_download.check(args.project, args.version)
                where = f"the GitHub release v{version} of {args.project}"
            else:
                release = packages.find_release(packages.packages_root(), args.project, args.version)
                files = packages.check_release(release)
                version, where = release.version, str(release.folder)
        except (InstallError, OSError) as exc:
            print(f"FAIL {exc.args[0] if exc.args else exc}", file=sys.stderr)
            return 1
        print(f"Release:    {where}")
        print(f"Version:    {current.version if current else '-'} -> {version}")
        print("Signature:  the signed record and every file below verify with the release key")
        for item in files:
            print(f"  {item.sha256}  {item.name}  {item.size} bytes")
        print("Nothing was changed. Run the same command without --preview to apply it.")
        return 0
    if not confirm(args, "Update" if expect_installed else "Install", f"{args.project} in {target}"):
        return 1
    reinstall = getattr(args, "reinstall", False)
    if reinstall and not args.version:
        # the version in use and not whatever is newest now
        args.version = current.version if current else None
    options = {"version": args.version, "allow_downgrade": getattr(args, "allow_downgrade", False), "reinstall": reinstall,
               "progress": lambda _phase, message: print(f"  {message}")}
    if _releases():
        result = release_download.install(args.project, target, **options)
    else:
        result = packages.install(args.project, packages.packages_root(), target, **options)
    print(("OK  " if result.ok else "FAIL ") + result.message)
    for note in result.notes:
        print("NOTE " + note)
    return 0 if result.ok else 1


def verify(args: argparse.Namespace) -> int:
    """`verify <project>`: 0 when every file of the release is as it was installed, 1 otherwise."""
    try:
        current, missing, changed = packages.verify_installed(_target(args), args.project)
    except (InstallError, OSError) as exc:
        print(f"FAIL {exc.args[0] if exc.args else exc}", file=sys.stderr)
        return 1
    if not missing and not changed:
        print(f"OK  {args.project} {current.version}: every file of the release is there and unchanged.")
        return 0
    for name in missing:
        print(f"MISSING {name}")
    for name in changed:
        print(f"CHANGED {name}")
    print(f"{args.project} {current.version}: {len(missing)} missing, {len(changed)} changed. A changed file may be a setting of yours; "
          f"`update {args.project} --reinstall` puts the release in place again and keeps this copy aside.")
    return 1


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
        if not save_settings(**changes):
            print("The settings file could not be written: nothing was saved.", file=sys.stderr)
            return 1
        print("Saved.")
    if packages.update_source() == packages.SOURCE_PACKAGES:
        print("Source: packages (the signed releases of a folder; no GitHub and no network).")
        print(f"Folder of releases: {packages.packages_root() or '(not set: give --packages-root)'}")
        print(f"Install folder:     {packages.install_dir()}")
        print(f"Packages:           {packages.package_arch()}")
        print("`source --set releases` takes the same signed packages from the GitHub releases; `source --set github` goes back to the git checkouts of GitHub (or of the mirror of source_base_url).")
    elif _releases():
        print("Source: releases (the signed packages of the GitHub releases, checked with the release key before anything is installed).")
        print(f"Install folder:     {packages.install_dir()}")
        print(f"Packages:           {packages.package_arch()}")
        print("`source --set packages` installs from a folder, with no network.")
    else:
        print("Source: github (git checkouts, from GitHub or from the mirror of source_base_url).")
        print("`source --set packages` installs the signed releases of a folder, with no GitHub.")
    return 0
