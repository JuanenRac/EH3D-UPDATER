# =============================================================================
# EH3D-UPDATER - Dynamic project entry helpers: registry.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Runtime representation of a repository-owned EH3D manifest.

This module deliberately contains no project catalogue.  A repository enters
the ecosystem by publishing a valid ``eh3d.project.json``; discovery in
the dashboard and updater creates one ``ProjectEntry`` from that file.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .project_manifest import ManifestComponent, MANIFEST_FILE, ProjectManifest


GITHUB_OWNER = "JuanenRac"

#: The shared contracts repository of the family: the one a manifest's `min_common` is compared with.
COMMON_REPO = "EH3D-COMMON"
GITHUB_BRANCH = "main"


@dataclass(frozen=True)
class ProjectEntry:
    """Generic project data read from one repository manifest."""

    name: str
    stack: str
    version_file: str
    pattern: str | dict[str, str]
    note: str = ""
    deploy: str = "user-pc"
    tech: tuple[str, ...] = ()
    notes: str = ""
    maturity: str = "scaffolding"
    role: str = "service"
    family: str = ""
    parent: str | None = None
    # Real, optional live-status probe target - see ProjectManifest's own
    # field comments. None/None means "not a network service".
    service_port: int | None = None
    service_health_path: str | None = None
    service_systemd_unit: str | None = None
    #: The repository's real default branch (GitHub reports it when listing).
    default_branch: str = GITHUB_BRANCH
    #: Independently versioned components declared by a schema 1.1 manifest (empty otherwise).
    components: tuple[ManifestComponent, ...] = ()
    #: The sibling repositories that have to be installed before this one (schema 1.1).
    depends_on: tuple[str, ...] = ()
    #: The oldest version of the shared contracts the project says it works with (`min_common` of the manifest); None when it says nothing.
    min_common: str | None = None


def entry_from_manifest(manifest: ProjectManifest) -> ProjectEntry:
    """Create a runtime entry using only data owned by its repository."""
    return ProjectEntry(
        name=manifest.name,
        stack=manifest.stack,
        version_file=manifest.native_version_file,
        pattern=manifest.native_version_pattern,
        note=manifest.build,
        deploy=manifest.deployment_target,
        tech=manifest.technologies,
        notes=manifest.notes,
        maturity=manifest.maturity,
        role=manifest.role,
        family=manifest.family,
        parent=manifest.parent,
        service_port=manifest.service_port,
        service_health_path=manifest.service_health_path,
        service_systemd_unit=manifest.service_systemd_unit,
        components=manifest.components,
        depends_on=manifest.depends_on,
        min_common=manifest.min_common,
    )


def github_raw_url(entry: ProjectEntry, *, owner: str = GITHUB_OWNER, branch: str | None = None) -> str:
    """Return the raw GitHub URL for a repository manifest."""
    branch = branch or entry.default_branch
    return f"https://raw.githubusercontent.com/{owner}/{entry.name}/{branch}/{MANIFEST_FILE}"


def github_native_version_url(entry: ProjectEntry, *, owner: str = GITHUB_OWNER, branch: str | None = None) -> str:
    """Return the native version-source URL declared in the manifest."""
    branch = branch or entry.default_branch
    return f"https://raw.githubusercontent.com/{owner}/{entry.name}/{branch}/{entry.version_file}"


#: Where the repositories are cloned and fetched from when nothing else is set.
DEFAULT_SOURCE_BASE = f"https://github.com/{GITHUB_OWNER}"


def source_base() -> str:
    """The address the repositories are cloned and fetched from: the environment variable `EH3D_UPDATER_SOURCE_BASE`, else the setting `source_base_url`, else
    GitHub. A mirror is an `https://` address or a folder of this computer that holds one repository per project (`<base>/<project>`). A value that is neither
    is not used, and GitHub stays the source. With the default signature policy a mirror cannot serve anything else: only a release tag signed with the release
    key is installed, wherever it comes from."""
    import os

    from .settings import load_settings

    raw = os.environ.get("EH3D_UPDATER_SOURCE_BASE") or load_settings().get("source_base_url")
    if isinstance(raw, str):
        text = raw.strip().rstrip("/\\")
        if text.lower().startswith("https://") and len(text) > len("https://"):
            return text
        if text and Path(text).is_dir():
            return text
    return DEFAULT_SOURCE_BASE


def github_repo_url(entry: ProjectEntry, *, owner: str = GITHUB_OWNER) -> str:
    """Return the address of the repository: on the configured source (see `source_base`) for the owner of the family, on GitHub for any other owner."""
    if owner == GITHUB_OWNER:
        return f"{source_base()}/{entry.name}"
    return f"https://github.com/{owner}/{entry.name}"


def github_actions_url(entry: ProjectEntry, *, owner: str = GITHUB_OWNER) -> str:
    """Return the project's GitHub Actions page."""
    return f"https://github.com/{owner}/{entry.name}/actions"


def github_issues_url(entry: ProjectEntry, *, owner: str = GITHUB_OWNER) -> str:
    """Return the project's GitHub issues page."""
    return f"https://github.com/{owner}/{entry.name}/issues"
