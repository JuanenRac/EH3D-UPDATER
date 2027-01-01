# =============================================================================
# EH3D-UPDATER - Entry point: main.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
#
# Runs on the user's own Windows/Linux/macOS dev machine, or anywhere else
# with the same ecosystem checkout layout - every project as a sibling
# directory under one workspace root, same assumption EH3D-FLASHER/
# EH3D-TESTER's own build scripts already make.
#
# Bare invocation (no arguments, or double-clicked) launches the QML desktop
# GUI (qt_gui.py, PySide6/Qt Quick).  The old Tkinter shell stays as a
# compatibility fallback only when
# the optional GUI package was not installed. `--cli` switches to the
# headless argparse CLI below, with three subcommands:
#   status              - what's installed, what version, what's on GitHub
#   install <project>   - clone + build ONE project that isn't installed yet
#   update  <project>   - pull + rebuild ONE project that IS installed
# install/update are deliberately separate from status and always take an
# explicit project name - there is no "update everything" - see
# install.py's own header comment for why. Four more commands never change a
# project's code on their own: `check` (notify only), `clean-backups`,
# `restore-backup` and `evidence`.
#
# GUI imports are only attempted after --cli has been ruled out.  A genuinely
# headless CM5 therefore never needs Qt, tkinter or a display to run
# `eh3d-updater --cli status`.
# =============================================================================
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__, commits, common_gate, logs, packages, packages_cli, profiles, settings, signature
from .dependencies import DependencyError, install_order
from .detect import LocalStatus, discover_workspace
from .evidence import export_evidence, has_records, verify_chain
from .github_client import RemoteStatus, discover_remote_projects, fetch_all
from .install import (
    InstallError,
    backups_to_keep,
    clean_workspace,
    install_or_update,
    list_backups,
    plan_install,
    preview_update,
    restore_backup,
    recover_interrupted_promotions,
)
from .notify import send_notification
from .registry import COMMON_REPO


def default_workspace_root() -> Path:
    """This project's own parent directory - correct as long as
    EH3D-UPDATER itself was checked out the same way every other
    ecosystem project is (a sibling of the other 55 under one common
    parent) - the standard layout this whole tool assumes throughout.
    Always overridable with --workspace for anything else (a CM5 install
    under a different path, a CI checkout, ...)."""
    candidate = Path(__file__).resolve().parents[3]
    # Only a source checkout (src/eh3d_updater/ inside a folder holding this
    # project's own manifest) has the sibling layout; installed as a normal
    # package the parents point into the Python installation, which must
    # never be used as a workspace.
    if (Path(__file__).resolve().parents[2] / "eh3d.project.json").is_file():
        return candidate
    return Path.cwd()


def resolve_workspace_root() -> Path:
    """Real user request: the GUI's "Browse" used to reset back to
    `default_workspace_root()` on every single launch, with no way to
    remember a different one. Prefers a previously chosen, still-real
    directory (`settings.get_saved_workspace_root()` already refuses a
    saved path that no longer exists) over the parent-directory
    heuristic - used only by the GUI launch paths below; `--cli`
    subcommands keep resolving `default_workspace_root()` directly so a
    script's own behavior never depends on a GUI preference saved on the
    same machine.
    """
    if _from_packages():
        # the folder the releases are installed in, never the folder of the source checkouts
        return packages.install_dir()
    return settings.get_saved_workspace_root() or default_workspace_root()


def _from_packages() -> bool:
    """Built packages are installed, from a folder or from the GitHub releases, and not git checkouts."""
    return packages.update_source() in (packages.SOURCE_PACKAGES, packages.SOURCE_RELEASES)


#: Exit code of `check` when something can be updated (0: nothing to do).
EXIT_UPDATES_AVAILABLE = 10
EXIT_NOT_CHECKED = packages_cli.EXIT_NOT_CHECKED


def _same_version(local: LocalStatus, remote: RemoteStatus | None) -> bool:
    return (
        local.installed and local.version is not None and remote is not None and remote.version is not None
        and not local.version < remote.version and not remote.version < local.version
    )


def _commit_states(locals_: list[LocalStatus], remotes: dict[str, RemoteStatus]) -> dict[str, str]:
    """For every installed project whose version equals GitHub's, whether
    the remote has commits the checkout does not (one `git ls-remote` each).
    With the release policy what is installed is the newest release tag, not the
    branch: `remotes` then carries the version of that tag, and the commits are
    compared with it."""
    releases = signature.current_policy().release_tags
    if releases:
        commits.apply_release_versions({ls.entry.name: ls.path for ls in locals_ if ls.installed}, remotes)
    same = {
        ls.entry.name: ls.path for ls in locals_ if _same_version(ls, remotes.get(ls.entry.name))
    }
    return commits.commit_states(same, releases=releases)


def _state_label(local: LocalStatus, remote: RemoteStatus | None, commit: str | None = None) -> str:
    if not local.installed:
        return "not installed"
    if local.version is None:
        return "unknown (local)"
    if remote is None:
        return "installed (not checked)"
    if remote.version is None:
        return f"installed, GitHub unknown ({remote.error})"
    if local.version < remote.version:
        return "OUTDATED"
    if remote.version < local.version:
        return "ahead of GitHub"
    if commit == commits.NEW_COMMITS:
        return "NEW COMMITS"
    return "up to date"


def _ignored(discovery) -> list[dict[str, str]]:
    """The folders of the workspace that were left out and why, from the errors of the discovery (`<folder>: invalid manifest: <reason>`). The error that says the workspace itself is missing is not a folder."""
    out: list[dict[str, str]] = []
    for error in discovery.errors:
        if error.startswith("workspace does not exist"):
            continue
        folder, _, reason = error.partition(": ")
        out.append({"folder": folder, "reason": reason or error})
    return out


def _say_ignored(ignored: list[dict[str, str]]) -> None:
    """One line on stderr for each folder that is left out, so that a program that is on the disk does not vanish without a word."""
    for item in ignored:
        print(f"IGNORED {item['folder']}: {item['reason']}", file=sys.stderr)


def _common_notices(locals_: list[LocalStatus]) -> list[common_gate.CommonNotice]:
    """The projects that ask for a newer shared contracts repository than the installed one (a notice only, never a hold)."""
    installed = next((str(ls.version) for ls in locals_ if ls.installed and ls.version and ls.entry.name == COMMON_REPO), None)
    return common_gate.notices_for(((ls.entry.name, ls.entry.min_common) for ls in locals_), installed, settings.min_common_mode())


def cmd_status(args: argparse.Namespace) -> int:
    if _from_packages():
        return packages_cli.status(args)
    workspace_root = Path(args.workspace).resolve() if args.workspace else default_workspace_root()
    # Real bug fixed here, found while adding --json: this line (and the
    # --offline notice below) printed to stdout unconditionally, ahead of
    # everything else - the exact opposite of what --json promises a
    # script piping this output into `json.loads()`. Every diagnostic
    # stdout print in this function is now gated on `not args.json`;
    # informational GitHub-check messages already went to stderr, so
    # those needed no change.
    if not args.json:
        print(f"Workspace root: {workspace_root}")
        print(signature_summary())
    local_discovery = discover_workspace(workspace_root)
    ignored = _ignored(local_discovery)
    _say_ignored(ignored)
    local_by_name = {status.entry.name: status for status in local_discovery.projects}

    remotes: dict[str, RemoteStatus] = {}
    if not args.offline:
        print("Checking GitHub repository manifests...", file=sys.stderr)
        try:
            remote_discovery = discover_remote_projects()
            remotes = {status.entry.name: status for status in remote_discovery.projects}
            for error in remote_discovery.errors:
                print(f"WARNING: {error}", file=sys.stderr)
        except RuntimeError as exc:
            # Public GitHub API quotas can be exhausted on a developer PC.
            # Raw version reads still let an existing local workspace report
            # updates; automatic discovery resumes when a token is available.
            print(f"WARNING: remote discovery unavailable: {exc}", file=sys.stderr)
            remotes = fetch_all([status.entry for status in local_discovery.projects])
    elif not args.json:
        print("(--offline: not checking GitHub - showing local state only)")

    entries = {name: status.entry for name, status in local_by_name.items()}
    entries.update({name: status.entry for name, status in remotes.items()})
    try:
        profile = profiles.load_profile(getattr(args, "profile", None))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if profile is not None:
        entries = {name: entry for name, entry in entries.items() if profile.allows(name)}
    locals_ = [
        local_by_name.get(
            name,
            LocalStatus(entry=entry, path=workspace_root / name, installed=False, version=None),
        )
        for name, entry in sorted(entries.items(), key=lambda item: item[0].casefold())
    ]
    commit_map = {} if args.offline else _commit_states(locals_, remotes)
    for notice in _common_notices(locals_):
        print(f"WARNING: {common_gate.describe(notice, COMMON_REPO)}", file=sys.stderr)

    if args.json:
        # Real, scripting-friendly shape - every field the human-readable
        # table below also shows, plus the real local checkout path (not
        # printed by the table at all) - never a second, independently-
        # drifting summary of the same discovery data.
        payload = {
            "workspace_root": str(workspace_root),
            "offline": bool(args.offline),
            "ignored": ignored,
            "projects": [
                {
                    "name": ls.entry.name,
                    "maturity": ls.entry.maturity,
                    "role": ls.entry.role,
                    "stack": ls.entry.stack,
                    "installed": ls.installed,
                    "path": str(ls.path),
                    "local_version": str(ls.version) if ls.version else None,
                    "github_version": str(remotes[ls.entry.name].version) if ls.entry.name in remotes and remotes[ls.entry.name].version else None,
                    "state": _state_label(ls, remotes.get(ls.entry.name), commit_map.get(ls.entry.name)),
                    "commit_state": commit_map.get(ls.entry.name),
                    "deployment_target": ls.entry.deploy,
                    "components": [
                        {"name": c.name, "kind": c.kind, "version": c.version, "target": c.target}
                        for c in (remotes[ls.entry.name].entry.components if ls.entry.name in remotes else ls.entry.components)
                    ],
                }
                for ls in locals_
            ],
        }
        installed_count = sum(1 for ls in locals_ if ls.installed)
        outdated_count = sum(1 for ls in locals_ if _state_label(ls, remotes.get(ls.entry.name)) == "OUTDATED")
        payload["installed_count"] = installed_count
        payload["outdated_count"] = outdated_count
        payload["new_commits_count"] = sum(1 for state in commit_map.values() if state == commits.NEW_COMMITS)
        payload["total"] = len(locals_)
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    name_w = max((len(p.name) for p in entries.values()), default=7) + 2
    # Dynamic like name_w above - a fixed width silently ran stack values
    # like "python-qtquick" (14 chars) straight into the LOCAL column with
    # no separating space the moment a stack name grew past the old fixed 12.
    stack_w = max((len(p.stack) for p in entries.values()), default=5) + 2
    header = f"{'PROJECT':<{name_w}}{'MATURITY':<13}{'ROLE':<10}{'STACK':<{stack_w}}{'LOCAL':<10}{'GITHUB':<10}{'STATE'}"
    print(header)
    print("-" * len(header))

    outdated = 0
    new_commits = 0
    for ls in locals_:
        remote = remotes.get(ls.entry.name)
        local_v = str(ls.version) if ls.version else ("-" if not ls.installed else "?")
        remote_v = str(remote.version) if remote and remote.version else ("-" if args.offline else "?")
        state = _state_label(ls, remote, commit_map.get(ls.entry.name))
        if state == "OUTDATED":
            outdated += 1
        elif state == "NEW COMMITS":
            new_commits += 1
        print(
            f"{ls.entry.name:<{name_w}}{ls.entry.maturity:<13}{ls.entry.role:<10}"
            f"{ls.entry.stack:<{stack_w}}{local_v:<10}{remote_v:<10}{state}"
        )

    print()
    installed_count = sum(1 for ls in locals_ if ls.installed)
    summary = f"{installed_count}/{len(locals_)} installed, {outdated} outdated"
    if new_commits:
        summary += f", {new_commits} with new commits at the same version"
    if ignored:
        summary += f", {len(ignored)} ignored (invalid manifest)"
    print(summary + (" (GitHub not checked)" if args.offline else ""))
    if outdated or new_commits:
        print("Run `eh3d-updater update <project>` to update one by hand - never automatic, see this tool's own README.")
    if args.notes:
        print("\nNotes (what's actually real per project, from its own manifest):")
        for ls in locals_:
            entry = ls.entry
            parent_suffix = f" (child of {entry.parent})" if entry.parent else ""
            print(f"\n{entry.name} [{entry.family}{parent_suffix}]")
            print(f"  {entry.notes or '(no notes recorded for this project yet)'}")
            if entry.tech:
                print(f"  Tech: {', '.join(entry.tech)}")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    """Notify-only: reports what could be updated, changes nothing. Exits
    EXIT_UPDATES_AVAILABLE when something can be, so a scheduled task can act
    on the code; with --notify it also shows a desktop notification."""
    if _from_packages():
        return packages_cli.check(args)
    workspace_root = Path(args.workspace).resolve() if args.workspace else default_workspace_root()
    local_discovery = discover_workspace(workspace_root)
    _say_ignored(_ignored(local_discovery))
    installed = [status for status in local_discovery.projects if status.installed]
    try:
        profile = profiles.load_profile(getattr(args, "profile", None))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if profile is not None:
        installed = [status for status in installed if profile.allows(status.entry.name)]
    remotes = fetch_all([status.entry for status in installed])
    # first, because with the release policy it puts the released versions in `remotes`
    commit_map = _commit_states(installed, remotes)
    pending: list[str] = []
    for status in installed:
        remote = remotes.get(status.entry.name)
        if remote is not None and remote.version is not None and status.version is not None and status.version < remote.version:
            pending.append(f"{status.entry.name} {status.version} -> {remote.version}")
    unchecked: list[str] = []
    for status in installed:
        name = status.entry.name
        remote = remotes.get(name)
        if remote is None or remote.version is None:
            unchecked.append(f"{name} ({remote.error if remote is not None and remote.error else 'no answer'})")
        elif status.version is None:
            unchecked.append(f"{name} (the installed version cannot be read)")
        elif commit_map.get(name) == commits.UNKNOWN and (status.path / ".git").is_dir():
            unchecked.append(f"{name} (its commits cannot be compared)")
    packages_cli.say_unchecked(unchecked)
    pending += [
        f"{name} (new commits at the same version)"
        for name, state in sorted(commit_map.items()) if state == commits.NEW_COMMITS
    ]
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


def cmd_clean_backups(args: argparse.Namespace) -> int:
    workspace_root = Path(args.workspace).resolve() if args.workspace else default_workspace_root()
    keep = backups_to_keep() if args.keep is None else args.keep
    print(f"Folder of git checkouts: {workspace_root}")
    if _from_packages():
        print("The programs installed from releases are not touched.")
    try:
        report = clean_workspace(workspace_root, keep=keep, dry_run=args.dry_run)
    except InstallError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    verb = "Would remove" if args.dry_run else "Removed"
    for folder in report.backups + report.staging:
        print(f"{verb} {folder}")
    print(f"{verb} {len(report.backups)} previous installation(s) and {len(report.staging)} leftover staging folder(s); kept the newest {keep} per project.")
    return 0


def cmd_restore_backup(args: argparse.Namespace) -> int:
    if _from_packages():
        return packages_cli.restore_backup(args)
    workspace_root = Path(args.workspace).resolve() if args.workspace else default_workspace_root()
    if args.list:
        found = list_backups(workspace_root, args.project)
        for folder in found.get(args.project, []):
            print(folder.name)
        return 0
    result = restore_backup(args.project, workspace_root, backup=args.backup)
    print(("OK  " if result.ok else "FAIL ") + result.message)
    return 0 if result.ok else 1


def cmd_evidence(args: argparse.Namespace) -> int:
    if args.workspace:
        workspace_root = Path(args.workspace).resolve()
    else:
        # the installs from releases are written down in the folder they are installed in
        workspace_root = packages.install_dir() if _from_packages() else default_workspace_root()
    problems = verify_chain(workspace_root)
    if args.export:
        destination = export_evidence(workspace_root, Path(args.export))
        print(f"Evidence exported to {destination}")
    for problem in problems:
        print(f"PROBLEM {problem}", file=sys.stderr)
    if not has_records(workspace_root):
        print(f"No attempt is recorded in {workspace_root}: there is nothing to verify.")
    elif not problems:
        print("Evidence chain intact.")
    return 1 if problems else 0


def cmd_verify(args: argparse.Namespace) -> int:
    if not _from_packages():
        print("`verify` checks an installed release; a git checkout is compared with `git status`.", file=sys.stderr)
        return 1
    return packages_cli.verify(args)


def cmd_install(args: argparse.Namespace) -> int:
    return _install_or_update(args, expect_installed=False)


def cmd_update(args: argparse.Namespace) -> int:
    return _install_or_update(args, expect_installed=True)


def _install_or_update(args: argparse.Namespace, *, expect_installed: bool) -> int:
    if _from_packages():
        return packages_cli.install_or_update(args, expect_installed=expect_installed)
    if getattr(args, "version", None) or getattr(args, "allow_downgrade", False) or getattr(args, "reinstall", False):
        print("--version, --allow-downgrade and --reinstall belong to the packaged releases (`source --set packages`).", file=sys.stderr)
        return 1
    if getattr(args, "accept_unavailable_validation", False):
        # An explicit, per-run opt-in: the install still refuses by default.
        os.environ["EH3D_UPDATER_ACCEPT_UNAVAILABLE_VALIDATION"] = "1"
    workspace_root = Path(args.workspace).resolve() if args.workspace else default_workspace_root()
    if not getattr(args, "preview", False):
        # an update cut between its two renames leaves no folder: it is finished or undone before asking whether the project is there
        for line in recover_interrupted_promotions(workspace_root):
            print(line)
    local_discovery = discover_workspace(workspace_root)
    local_by_name = {status.entry.name: status.entry for status in local_discovery.projects}
    entry = local_by_name.get(args.project)

    # GitHub discovery makes a just-added manifest project installable without
    # an updater release or a hard-coded registry row.
    if entry is None or not expect_installed:
        try:
            remote_discovery = discover_remote_projects()
        except RuntimeError as exc:
            print(f"Unable to discover GitHub projects: {exc}", file=sys.stderr)
            return 1
        remote_by_name = {status.entry.name: status.entry for status in remote_discovery.projects}
        entry = remote_by_name.get(args.project, entry)

    if entry is None:
        print(f"Unknown ecosystem project: {args.project!r}", file=sys.stderr)
        print("The project must expose a valid eh3d.project.json on GitHub.", file=sys.stderr)
        return 1

    try:
        profile = profiles.load_profile(getattr(args, "profile", None))
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if profile is not None and not profile.allows(entry.name):
        print(f"{entry.name} is not part of the {profile.name!r} profile.", file=sys.stderr)
        return 1

    path = workspace_root / entry.name
    already_installed = path.is_dir()
    if expect_installed and not already_installed:
        print(f"{entry.name} isn't installed yet at {path} - use `install`, not `update`, the first time.", file=sys.stderr)
        return 1
    if not expect_installed and already_installed:
        print(f"{entry.name} already exists at {path} - use `update`, not `install`, for an existing checkout.", file=sys.stderr)
        return 1

    if expect_installed and getattr(args, "preview", False):
        try:
            preview = preview_update(entry, workspace_root)
        except InstallError as exc:
            print(f"FAIL {exc.args[0] if exc.args else exc}", file=sys.stderr)
            return 1
        print(f"Candidate commit: {preview.commit}")
        print(f"Author:           {preview.author}")
        print(f"Version:          {preview.installed_version} -> {preview.version}")
        print(f"Signature:        {preview.signature}")
        if preview.changed_scripts:
            print("Build/tool files changed since the installed commit:")
            for name in preview.changed_scripts:
                print(f"  {name}")
        else:
            print("Build/tool files changed since the installed commit: none")
        print("Nothing was changed. Run the same command without --preview to apply it.")
        return 0

    if not getattr(args, "preview", False) and not packages_cli.confirm(args, "Update" if expect_installed else "Install", f"{entry.name} in {workspace_root}"):
        return 1

    if entry.note:
        print(f"Note: {entry.note}")
    if expect_installed or not getattr(args, "preview", False):
        print(f"{'Updating' if expect_installed else 'Installing'} {entry.name} into {workspace_root} ...")

    results = []
    missing_needed: list = []
    if entry.depends_on:
        # the siblings the project needs are installed first (only the ones that are missing: an installed one is left as it is)
        known = {e.name: e for e in local_by_name.values()}
        try:
            known.update({status.entry.name: status.entry for status in discover_remote_projects().projects})
            order = install_order(entry.name, {n: e.depends_on for n, e in known.items()})
        except (RuntimeError, DependencyError) as exc:
            print(f"Cannot work out what {entry.name} needs: {exc}", file=sys.stderr)
            return 1
        missing_needed = [known[needed] for needed in order[:-1] if not (workspace_root / needed).is_dir()]

    if not expect_installed and getattr(args, "preview", False):
        for line in plan_install(entry, workspace_root, missing_needed, build=not args.no_build):
            print(line)
        return 0

    for needed in missing_needed:
        print(f"Installing {needed.name}, which {entry.name} needs ...")
        step = install_or_update(needed, workspace_root, build=not args.no_build)
        results.extend(step)
        if not all(r.ok for r in step):
            for r in results:
                print(("OK  " if r.ok else "FAIL ") + r.message)
            return 1
    results.extend(install_or_update(entry, workspace_root, build=not args.no_build))
    ok = all(r.ok for r in results)
    for r in results:
        print(("OK  " if r.ok else "FAIL ") + r.message)
    return 0 if ok else 1


def signature_summary() -> str:
    """The one line `status` prints about the commit-signature policy in force."""
    policy = signature.current_policy()
    if policy.release_tags:
        return "Signatures: release (only the newest release tag signed with the release key is installed; `signature` shows how to change it)"
    if policy.required:
        return "Commit signatures: require (an unsigned commit is refused; `signature` shows how to change it)"
    return "Commit signatures: warn (an unsigned commit is installed with a warning; `signature --set release` installs only signed releases)"


def cmd_signature(args: argparse.Namespace) -> int:
    """Shows the signature policy in force and, with `--set`, saves `release`, `warn` or `require` in the settings file."""
    if args.set:
        if signature.mode_locked_by_environment():
            print("EH3D_UPDATER_REQUIRE_SIGNED is set and wins over the saved choice: unset it first, nothing was saved.", file=sys.stderr)
            return 1
        if not signature.save_policy_mode(args.set):
            print(f"The settings file could not be written: nothing was saved, commit signatures are not '{args.set}'.", file=sys.stderr)
            return 1
        print(f"Saved: commit signatures are now '{args.set}'.")
    for line in signature.describe_policy(signature.current_policy()):
        print(line)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="eh3d-updater --cli",
        description="Detects, installs, and manually updates the EH3D ecosystem's own repositories on this machine.",
    )
    parser.add_argument("--version", action="version", version=f"eh3d-updater {__version__}")
    parser.add_argument("--log-file", metavar="FILE", help="Write the log of this run to FILE (default: a new cli_<time>.log in ~/.eh3d_updater/logs, as the window does).")
    parser.add_argument("--no-log", action="store_true", help="Do not write a log file for this run.")
    subparsers = parser.add_subparsers(dest="command")

    status_p = subparsers.add_parser("status", help="Show what's installed, its version, and the latest GitHub version of every project.")
    status_p.add_argument("--workspace", help="Workspace root to scan (default: this tool's own parent directory).")
    status_p.add_argument("--offline", action="store_true", help="Skip the GitHub check - local state only.")
    status_p.add_argument("--notes", action="store_true", help="Also print each project's real notes (family/parent, what's actually implemented, tech) below the table.")
    status_p.add_argument("--json", action="store_true", help="Machine-readable JSON instead of the human-readable table (ignores --notes).")
    status_p.add_argument("--profile", help="Only the projects of this station profile (default: the profile selected in the settings).")
    status_p.set_defaults(func=cmd_status)

    install_p = subparsers.add_parser("install", help="Clone and build ONE project that isn't installed yet.")
    install_p.add_argument("project", help="Exact project name (see `status` for the full list).")
    install_p.add_argument("--workspace", help="Workspace root (default: this tool's own parent directory).")
    install_p.add_argument("--no-build", action="store_true", help="Clone only - skip running the project's own build script.")
    install_p.add_argument("--profile", help="Refuse a project outside this station profile.")
    install_p.add_argument(
        "--preview", action="store_true",
        help="Show what the installation would do (what is cloned from where, what is installed first, the build check) and change nothing.",
    )
    install_p.add_argument(
        "--accept-unavailable-validation", action="store_true",
        help="Go on when the project's build check says it cannot validate here (a missing tool). Without this flag such an install is refused.",
    )
    install_p.set_defaults(func=cmd_install)

    update_p = subparsers.add_parser("update", help="Pull and rebuild ONE project that's already installed.")
    update_p.add_argument("project", help="Exact project name (see `status` for the full list).")
    update_p.add_argument("--workspace", help="Workspace root (default: this tool's own parent directory).")
    update_p.add_argument("--no-build", action="store_true", help="Pull only - skip running the project's own build script.")
    update_p.add_argument("--profile", help="Refuse a project outside this station profile.")
    update_p.add_argument(
        "--preview", action="store_true",
        help="Show the candidate commit, its author, signature state and the build/tool files it changes, then stop without updating.",
    )
    update_p.add_argument(
        "--accept-unavailable-validation", action="store_true",
        help="Go on when the project's build check says it cannot validate here (a missing tool). Without this flag such an install is refused.",
    )
    update_p.add_argument("--reinstall", action="store_true", help="Folder of releases only: put the version in use in place again (a damaged installation); the old copy is set aside.")
    update_p.set_defaults(func=cmd_update)

    for sub in (install_p, update_p):
        sub.add_argument("--yes", action="store_true", help="Do not ask before changing anything (needed when nobody is at a terminal; EH3D_UPDATER_ASSUME_YES=1 does the same).")
        sub.add_argument("--version", help="Folder of releases only: this release instead of the newest one.")
        sub.add_argument(
            "--allow-downgrade", action="store_true",
            help="Folder of releases only: allow --version to be older than the installed one. Nothing goes down without it.",
        )

    source_p = subparsers.add_parser(
        "source", help="Show where updates come from (a folder of signed releases, the default, or GitHub); the options change it.",
    )
    source_p.add_argument("--set", choices=packages.SOURCES, help="packages: the signed releases of a folder. releases: the signed packages of the GitHub releases. github: the git checkouts.")
    source_p.add_argument("--packages-root", metavar="DIR", help="The folder of releases (the repositories with their dist folder, or a network share). Empty: the default.")
    source_p.add_argument("--install-dir", metavar="DIR", help="Where the releases are installed. Empty: the default.")
    source_p.set_defaults(func=packages_cli.source)

    check_p = subparsers.add_parser(
        "check", help="Notify only: list what could be updated and change nothing (exit code 10 when something can).",
    )
    check_p.add_argument("--workspace", help="Workspace root (default: this tool's own parent directory).")
    check_p.add_argument("--notify", action="store_true", help="Also show a desktop notification when updates are available.")
    check_p.add_argument("--quiet", action="store_true", help="Print nothing when everything is up to date.")
    check_p.add_argument("--profile", help="Only the projects of this station profile.")
    check_p.set_defaults(func=cmd_check)

    clean_p = subparsers.add_parser(
        "clean-backups", help="Remove kept previous installations (and leftover staging folders) beyond the newest N per project.",
    )
    clean_p.add_argument("--workspace", help="Workspace root (default: this tool's own parent directory).")
    clean_p.add_argument("--keep", type=int, default=None, help="Previous installations to keep per project (default: the setting backups_to_keep; 0 removes every one).")
    clean_p.add_argument("--dry-run", action="store_true", help="Only list what would be removed.")
    clean_p.set_defaults(func=cmd_clean_backups)

    restore_p = subparsers.add_parser(
        "restore-backup", help="Put the newest kept previous installation of ONE project back in place (the current one is kept too).",
    )
    restore_p.add_argument("project", help="Exact project name.")
    restore_p.add_argument("--workspace", help="Workspace root (default: this tool's own parent directory).")
    restore_p.add_argument("--backup", help="Folder name of the backup to restore (default: the newest).")
    restore_p.add_argument("--list", action="store_true", help="Only list the kept previous installations of the project.")
    restore_p.set_defaults(func=cmd_restore_backup)

    signature_p = subparsers.add_parser(
        "signature", help="Show whether only a signed release is installed (release, the default), an unsigned commit is refused (require) or installed with a warning (warn); --set changes it.",
    )
    signature_p.add_argument("--set", choices=("release", "warn", "require"), help="Save this choice in the settings file (the environment variable EH3D_UPDATER_REQUIRE_SIGNED wins over it).")
    signature_p.set_defaults(func=cmd_signature)

    verify_p = subparsers.add_parser("verify", help="Folder of releases only: check that the files of an installed release are all there and unchanged.")
    verify_p.add_argument("project", help="Exact project name.")
    verify_p.add_argument("--workspace", help="Install folder (default: the one of `source`).")
    verify_p.set_defaults(func=cmd_verify)

    evidence_p = subparsers.add_parser("evidence", help="Verify the hash chain of the evidence log, optionally exporting it as one JSON file.")
    evidence_p.add_argument("--workspace", help="Workspace root (default: this tool's own parent directory).")
    evidence_p.add_argument("--export", metavar="FILE", help="Write the entries and the verification result to FILE.")
    evidence_p.set_defaults(func=cmd_evidence)

    return parser


def take_picture(argv: list[str]) -> int:
    """The picture mode: ``--shot FILE.png`` opens the window, saves what it draws as a PNG file and closes.  The exit code is 0 when the file was
    written, 1 when it was not and 2 when the arguments are wrong.  Nothing is written beside the picture."""
    from . import shot

    try:
        request = shot.parse_shot_args(argv)
    except shot.ShotUsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return shot.EXIT_USAGE
    reason = shot.check_output(request)
    if reason is not None:
        print(f"error: the picture could not be taken: {reason}", file=sys.stderr)
        return shot.EXIT_FAILED
    try:
        from .qt_gui import launch_qt_shot
    except ImportError:
        print("error: the picture could not be taken: the Qt Quick GUI is not installed (run the project build to install PySide6)", file=sys.stderr)
        return shot.EXIT_FAILED
    return launch_qt_shot(request)


def main() -> int:
    from . import shot

    if shot.wants_picture(sys.argv[1:]):
        return take_picture(sys.argv[1:])
    if "--cli" not in sys.argv:
        extra = sys.argv[1:]
        if extra:
            # the window takes no argument: opening it and dropping them would hide a mistake
            parser = build_parser()
            if {"-h", "--help", "--version"} & set(extra):
                parser.parse_args(extra)
            parser.error(f"unexpected argument: {extra[0]} (the window takes none; put --cli before a command)")
        try:
            from .qt_gui import launch_qt_gui
        except ImportError:
            if _from_packages():
                print("The window for the folder of releases needs PySide6 (run build.bat/build.sh to install it). "
                      "The command line does the same: `eh3d-updater --cli status`.", file=sys.stderr)
                return 2
            # A checkout can still run its original dependency-free desktop
            # shell before `pip install -e '.[gui]'` has been performed. This
            # is a compatibility bridge, not the preferred visual path.
            try:
                from .gui import launch_gui
            except ImportError:
                print("The Qt Quick GUI is not installed and tkinter is unavailable. "
                      "Use `--cli` on a headless system, or run the project build "
                      "to install the optional PySide6 GUI runtime.", file=sys.stderr)
                return 2
            else:
                print("Qt Quick GUI runtime is not installed; starting the legacy "
                      "Tkinter fallback. Run build.bat/build.sh to enable the new "
                      "visual desktop interface.", file=sys.stderr)
                return launch_gui(resolve_workspace_root())
        else:
            return launch_qt_gui(resolve_workspace_root())

    argv = [a for a in sys.argv[1:] if a != "--cli"]
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        parser.print_help()
        return 0
    if getattr(args, "no_log", False):
        return args.func(args)
    log_file = Path(args.log_file) if getattr(args, "log_file", None) else None
    log_path = None
    try:
        with logs.cli_log(sys.argv[1:], version=__version__, file=log_file) as log_path:
            code = args.func(args)
    except Exception:
        # an unexpected error is in the log with its traceback; say where the log is before it reaches the terminal
        logs.announce_log(log_path, failed=True)
        raise
    logs.log_result(log_path, code)
    logs.announce_log(log_path, failed=code not in (0, EXIT_UPDATES_AVAILABLE))
    return code


if __name__ == "__main__":
    sys.exit(main())
