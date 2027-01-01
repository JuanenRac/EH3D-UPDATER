# =============================================================================
# EH3D-UPDATER - Qt Quick / QML GUI bridge: qt_gui.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""The visual QML shell over the updater's existing, conservative core.

This module deliberately contains no alternative update implementation.  QML
calls this bridge; the bridge calls the same discover_workspace(), GitHub
discovery and install_or_update() functions used by the CLI.  That keeps the
new game-like desktop presentation honest: it is visualising the real updater,
not a separate demo whose data can drift away from the command-line tool.

PySide6 is imported only when the desktop GUI is launched.  The CLI remains
stdlib-only and continues to work on a headless CM5 without Qt installed.
"""
from __future__ import annotations

import ctypes
import logging
import sys
import tempfile
import threading
import time
import traceback
import webbrowser
from pathlib import Path

from PySide6.QtCore import Property, QCoreApplication, QEvent, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow
from shiboken6 import getCppPointer, wrapInstance

from . import __version__, i18n, packages, profiles, release_download, settings, shot
from .commits import NEW_COMMITS, apply_release_versions, commit_states
from .detect import LocalStatus, discover_workspace
from .github_client import RemoteStatus, discover_remote_projects, fetch_all
from .install import InstallError, InstallResult, install_with_dependencies, is_running_checkout, list_backups, preview_update, restore_backup
from .logs import prune_logs
from .messages import coded, localize
from .registry import GITHUB_OWNER
from .signature import current_policy, mode_locked_by_environment, save_policy_mode
from .version_parse import Version


DEPLOY_ORDER = ("all", "cm5", "user-pc", "mobile", "wearable", "dev-server")

#: Row states that offer an update: GitHub is newer, or at the same version it has new commits.
_UPDATABLE_STATES = ("state_outdated", "state_new_commits")

#: Real, plain-text log file, one per real GUI run - the QML Activity Log
#: only ever shows the last 8 lines (see UpdaterBridge.activity's own
#: comment), so a real failure's own detail can already have scrolled out
#: of the visible window by the time someone notices something went
#: wrong. Every real activity line lands here too, unbounded, plus every
#: unhandled exception (including from a background thread, which Qt
#: would otherwise only ever print to a console this GUI doesn't have
#: when launched by double-click) - same real file-logger convention
#: this ecosystem's other desktop tools already use (e.g. EH3D-TESTER's
#: own `_file_logger`, HYDRA-UMC-OS-REBUILDER's own qt_gui.py).
LOGS_DIR = Path.home() / ".eh3d_updater" / "logs"


def _setup_file_logging() -> Path:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    log_path = LOGS_DIR / f"gui_{time.strftime('%Y%m%d_%H%M%S')}.log"
    logger = logging.getLogger("eh3d_updater.gui")
    logger.setLevel(logging.INFO)
    handler = logging.FileHandler(log_path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    logger.info("EH3D Updater GUI v%s starting - log file: %s", __version__, log_path)
    prune_logs(LOGS_DIR)

    def _log_unhandled(exc_type, exc_value, exc_tb) -> None:
        logger.error("UNHANDLED EXCEPTION:\n%s", "".join(traceback.format_exception(exc_type, exc_value, exc_tb)))
        sys.__excepthook__(exc_type, exc_value, exc_tb)

    sys.excepthook = _log_unhandled
    # sys.excepthook does not see the exceptions of threads: without this a worker that fails leaves nothing in the log when the window runs under pythonw
    import threading
    threading.excepthook = lambda args: _log_unhandled(args.exc_type, args.exc_value, args.exc_traceback)
    return log_path


_GUI_LOGGER = logging.getLogger("eh3d_updater.gui")


def _state_key(local: LocalStatus, remote: RemoteStatus | None, commit: str | None = None) -> str:
    if not local.installed:
        return "state_not_installed"
    if local.version is None:
        return "state_unknown_local"
    if remote is None:
        return "state_installed_not_checked"
    if remote.version is None:
        return "state_installed_github_unknown"
    if local.version < remote.version:
        return "state_outdated"
    if remote.version < local.version:
        return "state_ahead"
    if commit == NEW_COMMITS:
        return "state_new_commits"
    return "state_up_to_date"


class UpdaterBridge(QObject):
    """A small QML-facing state model over the actual updater services."""

    projectsChanged = Signal()
    selectionChanged = Signal()
    summaryChanged = Signal()
    statusChanged = Signal()
    busyChanged = Signal()
    activityChanged = Signal()
    operationChanged = Signal()
    languageChanged = Signal()
    deployOptionsChanged = Signal()
    signatureChanged = Signal()
    _remoteResult = Signal(object, object, object)
    _actionResult = Signal(str, object)
    _operationCheckpoint = Signal(str, object, str)
    _batchProject = Signal(int, int, str)
    _logLines = Signal(object)
    _restoreDone = Signal(str, object)

    def __init__(
        self,
        workspace_root: Path,
        log_file_path: Path | None = None,
        *,
        ephemeral: bool = False,
        lang: str | None = None,
        workspace_label: str | None = None,
    ):
        """`ephemeral` is the picture mode: no saved preference or profile is read, GitHub is not asked, and `lang` and
        `workspace_label` (what the window shows as the workspace) stand in for what the person had chosen."""
        super().__init__()
        self._ephemeral = ephemeral
        #: The folder of signed releases is the source (the default); the window of the picture mode keeps the plain one.
        self._packages = not ephemeral and packages.update_source() in (packages.SOURCE_PACKAGES, packages.SOURCE_RELEASES)
        #: The built packages come from the GitHub releases, not from a folder.
        self._releases = self._packages and packages.update_source() == packages.SOURCE_RELEASES
        self._workspace_root = workspace_root
        self._workspace_label = workspace_label
        self._logFilePath = str(log_file_path) if log_file_path else ""
        self._locals: list[LocalStatus] = []
        self._remotes: dict[str, RemoteStatus] = {}
        #: Per project: whether the remote has commits at the same version.
        self._commits: dict[str, str] = {}
        # Every real EH3D repository is "user-pc" - there is no CM5/server
        # role in this ecosystem, unlike HYDRA-UMC's, so no platform-specific
        # default is worth special-casing here (see gui.py's own
        # _default_deploy_filter() for the same reasoning).
        self._deploy = "all"
        self._selected = ""
        self._busy = False
        self._status = ""
        self._activity: list[str] = []
        self._operation_steps: list[dict[str, str]] = []
        self._operation_progress = 0
        self._active_phase = ""
        self._operation_visible = False
        self._batch_current = 1
        self._batch_total = 1
        self._batch_project = ""
        self._lang = lang or ("en" if ephemeral else i18n.resolve_initial_lang())
        self._profile = None if ephemeral else self._load_profile()
        self._remoteResult.connect(self._on_remote_result)
        self._actionResult.connect(self._on_action_result)
        self._operationCheckpoint.connect(self._on_operation_checkpoint)
        self._batchProject.connect(self._on_batch_project)
        self._logLines.connect(self._on_log_lines)
        self._restoreDone.connect(self._on_restore_done)
        self.refresh(ephemeral)

    @staticmethod
    def _load_profile() -> profiles.Profile | None:
        """The station profile in the settings, if any. A profile that is
        named but not defined restricts nothing here; the command line reports it."""
        try:
            return profiles.load_profile()
        except ValueError:
            return None

    def _allowed(self, name: str) -> bool:
        return self._profile is None or self._profile.allows(name)

    def _batch_allowed(self) -> bool:
        return self._profile is None or self._profile.allow_batch

    # -- QML-visible properties -----------------------------------------
    @Property(str, notify=languageChanged)
    def language(self) -> str:
        return self._lang

    @Property(str, constant=True)
    def appVersion(self) -> str:
        return __version__

    @Property(str, notify=statusChanged)
    def status(self) -> str:
        return self._status

    @Property(bool, notify=busyChanged)
    def busy(self) -> bool:
        return self._busy

    @Property(str, notify=summaryChanged)
    def workspaceRoot(self) -> str:
        return self._workspace_label or str(self._workspace_root)

    @Property("QStringList", notify=activityChanged)
    def activity(self) -> list[str]:
        return self._activity[-8:]

    @Property("QStringList", notify=activityChanged)
    def fullActivity(self) -> list[str]:
        """Every real activity line this session, unbounded - unlike
        `activity` above (deliberately capped to the last 8 for the
        always-visible log strip), this backs the real copyable/scrollable
        log view - real user feedback (see HYDRA-UMC-OS-REBUILDER's own
        identical fix): a truncated view has no way to show or copy
        anything that already scrolled out of it."""
        return self._activity

    @Property(str, constant=True)
    def logFilePath(self) -> str:
        return self._logFilePath

    @Property("QVariantList", notify=operationChanged)
    def operationSteps(self) -> list[dict[str, str]]:
        return self._operation_steps

    @Property(int, notify=operationChanged)
    def operationProgress(self) -> int:
        return self._operation_progress

    @Property(str, notify=operationChanged)
    def operationDetail(self) -> str:
        if not self._active_phase:
            return self.text("checkpoint_waiting")
        current = next((step for step in self._operation_steps if step["id"] == self._active_phase), None)
        return current["detail"] if current else self.text("checkpoint_waiting")

    @Property(bool, notify=operationChanged)
    def operationVisible(self) -> bool:
        """Whether the action panel should present the last approved flow.

        Keeping the checkpoint evidence visible after a result lets an
        operator review it. Selecting a different project returns the panel
        to its normal, project-specific action controls.
        """
        return self._operation_visible

    @Property(str, notify=operationChanged)
    def operationHeading(self) -> str:
        if self._batch_total <= 1:
            return self.text("checkpoint_title")
        return self._t(
            "checkpoint_batch_title",
            current=self._batch_current,
            total=self._batch_total,
            project=self._batch_project,
        )

    @Property(str, notify=selectionChanged)
    def selectedProject(self) -> str:
        return self._selected or self.text("selected_project_none")

    @Property(bool, notify=selectionChanged)
    def canInstall(self) -> bool:
        selected = self._selected_status()
        return selected is not None and not selected.installed

    @Property(bool, notify=selectionChanged)
    def canUpdate(self) -> bool:
        selected = self._selected_status()
        if selected is None or not selected.installed or selected.version is None:
            return False
        remote = self._remotes.get(selected.entry.name)
        if remote is None or remote.version is None:
            return False
        return selected.version < remote.version or self._commits.get(selected.entry.name) == NEW_COMMITS

    @Property(int, notify=summaryChanged)
    def missingCount(self) -> int:
        return sum(1 for item in self._locals if not item.installed)

    @Property(bool, notify=summaryChanged)
    def canInstallAll(self) -> bool:
        return self.missingCount > 0 and self._batch_allowed()

    @Property(bool, notify=selectionChanged)
    def canPreview(self) -> bool:
        """The update preview is offered for the same rows as the update itself."""
        return self.canUpdate

    @Property(bool, notify=selectionChanged)
    def canRestore(self) -> bool:
        """A kept previous installation exists for the selected, installed project."""
        selected = self._selected_status()
        if selected is None or not selected.installed:
            return False
        if self._packages:
            current = packages.installed(self._workspace_root, selected.entry.name)
            return bool(current and current.previous)
        return bool(list_backups(self._workspace_root, selected.entry.name).get(selected.entry.name))

    @Property(bool, notify=summaryChanged)
    def canUpdateAll(self) -> bool:
        return self.updateCount > 0 and self._batch_allowed()

    @Property(int, notify=summaryChanged)
    def discoveredCount(self) -> int:
        return len(self._locals)

    @Property(int, notify=summaryChanged)
    def installedCount(self) -> int:
        return sum(1 for item in self._locals if item.installed)

    @Property(int, notify=summaryChanged)
    def updateCount(self) -> int:
        return sum(
            1 for item in self._locals
            if _state_key(item, self._remotes.get(item.entry.name), self._commits.get(item.entry.name)) in _UPDATABLE_STATES
        )

    @Property("QVariantList", notify=deployOptionsChanged)
    def deployOptions(self) -> list[dict[str, str]]:
        return [
            {"key": key, "label": self._t("deploy_all", count=len(self._locals)) if key == "all" else self._t(f"deploy_{key}")}
            for key in DEPLOY_ORDER
        ]

    @Property("QVariantList", notify=projectsChanged)
    def projects(self) -> list[dict[str, object]]:
        ordered = sorted(
            self._locals,
            key=lambda item: (
                item.entry.family.casefold(),
                0 if item.entry.parent is None else 1,
                item.entry.name.casefold(),
            ),
        )
        visible: list[dict[str, object]] = []
        for item in ordered:
            entry = item.entry
            if self._deploy != "all" and entry.deploy != self._deploy:
                continue
            remote = self._remotes.get(entry.name)
            state_key = _state_key(item, remote, self._commits.get(entry.name))
            visible.append({
                "name": entry.name,
                "family": entry.family,
                "isChild": bool(entry.parent),
                "maturity": self.text(f"maturity_{entry.maturity}"),
                "role": self.text(f"role_{entry.role}"),
                "stack": entry.stack,
                "deploy": self.text(f"deploy_{entry.deploy}"),
                "local": str(item.version) if item.version else ("-" if not item.installed else "?"),
                "github": str(remote.version) if remote and remote.version else "-",
                "state": self.text(state_key),
                "stateKey": state_key,
                "notes": entry.notes or self.text("notes_empty"),
                "tech": ", ".join(entry.tech),
            })
        return visible

    # -- Localisation / selection ---------------------------------------
    @Slot(str, result=str)
    def text(self, key: str) -> str:
        return self._t(key)

    def _t(self, key: str, **kwargs: object) -> str:
        """Python-side translation helper; QML calls the no-keyword Slot."""
        if self._releases and f"rel_ui_{key}" in i18n.TRANSLATIONS["en"]:
            key = f"rel_ui_{key}"
        elif self._packages and f"pkg_ui_{key}" in i18n.TRANSLATIONS["en"]:
            key = f"pkg_ui_{key}"
        return i18n.t(self._lang, key, **kwargs)

    @Slot(str)
    def setLanguage(self, language: str) -> None:
        if language not in {code for code, _label in i18n.LANGUAGES}:
            return
        self._lang = language
        i18n.save_lang_preference(language)
        self.languageChanged.emit()
        self.selectionChanged.emit()
        self.deployOptionsChanged.emit()
        self.projectsChanged.emit()
        self.summaryChanged.emit()

    @Property(bool, notify=signatureChanged)
    def requireSigned(self) -> bool:
        """The switch of the window: on when something must verify before it is installed (`release`, the default, or `require`), off for `warn`."""
        if self._packages:
            return True  # a release of a folder is always verified; there is nothing to switch off
        return False if self._ephemeral else current_policy().required

    @Property(bool, notify=signatureChanged)
    def signatureLocked(self) -> bool:
        """True when the environment variable decides the mode, so the switch is shown but cannot change it."""
        return self._packages or mode_locked_by_environment()

    @Slot(bool)
    def setRequireSigned(self, required: bool) -> None:
        if self._ephemeral or self.signatureLocked:
            self.signatureChanged.emit()
            return
        # on is the safe default (only signed releases); off installs the tip of the branch with a warning
        if save_policy_mode("release" if required else "warn"):
            self._append_activity(self.text("log_signature_require" if required else "log_signature_warn"))
        else:
            self._append_activity(self.text("msg_settings_not_saved"))
        self.signatureChanged.emit()

    @Slot(str)
    def setDeploy(self, deploy: str) -> None:
        if deploy in DEPLOY_ORDER:
            self._deploy = deploy
            self.projectsChanged.emit()

    @Slot(str)
    def selectProject(self, name: str) -> None:
        # Do not allow a second row to hide the evidence while an actual
        # install/update thread is still running. Once it ends, a new row is
        # precisely the operator's cue to return to the normal action panel.
        if self._busy and self._operation_visible:
            return
        self._selected = name if any(item.entry.name == name for item in self._locals) else ""
        if self._operation_visible:
            self._operation_visible = False
            self.operationChanged.emit()
        self.selectionChanged.emit()

    @Slot(str)
    def setWorkspaceUrl(self, url: str) -> None:
        path = QUrl(url).toLocalFile() if url.startswith("file:") else url
        if not path:
            return
        if self._busy:
            # the thread at work reads the folder for each project: the ones left would go to the new one
            self._append_activity(self.text("msg_folder_busy"))
            return
        self._workspace_root = Path(path)
        # Real user request: remember this choice - previously reset to
        # main.py's own default_workspace_root() on every single launch.
        if self._packages:
            saved = settings.save_settings(packages_install_dir=str(self._workspace_root))
        else:
            saved = settings.save_workspace_root(self._workspace_root)
        if not saved:
            self._append_activity(self.text("msg_settings_not_saved"))
        self._append_activity(self.text("log_workspace_changed").format(path=self._workspace_root))
        self.summaryChanged.emit()
        self.refresh(False)

    @Slot()
    def openSelectedGithub(self) -> None:
        if not self._selected:
            return
        if self._releases:
            webbrowser.open(f"https://github.com/{GITHUB_OWNER}/{self._selected}/releases")
            return
        if self._packages:
            root = packages.packages_root()
            releases = packages.releases_of(root, self._selected) if root is not None else []
            if releases:
                webbrowser.open(releases[0].folder.resolve().as_uri())
            return
        webbrowser.open(f"https://github.com/{GITHUB_OWNER}/{self._selected}")

    def _package_rows(self, read_releases: bool) -> tuple[list[LocalStatus], dict[str, RemoteStatus], tuple[str, ...]]:
        """The rows of the window from the install folder and, with `read_releases`, from the folder of releases."""
        if self._releases:
            return self._release_rows(read_releases)
        root = packages.packages_root()
        available: dict = {}
        errors: tuple[str, ...] = ()
        if read_releases:
            try:
                available = packages.scan_releases(root)
            except InstallError as exc:
                errors = (localize(self._lang, exc.args[0] if exc.args else exc),)
            if not errors and not available and not packages.installed_names(self._workspace_root):
                errors = (localize(self._lang, coded("pkg_folder_empty", path=str(root))),)
        rows: list[LocalStatus] = []
        remotes: dict[str, RemoteStatus] = {}
        for name in sorted(set(available) | set(packages.installed_names(self._workspace_root))):
            if not self._allowed(name):
                continue
            entry = packages.entry_for(root, name)
            current = packages.installed(self._workspace_root, name)
            rows.append(LocalStatus(
                entry=entry,
                path=self._workspace_root / name,
                installed=current is not None,
                version=Version.from_string(current.version) if current else None,
            ))
            if read_releases:
                newest = available.get(name)
                remotes[name] = RemoteStatus(entry=entry, version=Version.from_string(newest[0].version) if newest else None)
        return rows, remotes, errors

    def _release_rows(self, read_releases: bool) -> tuple[list[LocalStatus], dict[str, RemoteStatus], tuple[str, ...]]:
        """The rows of the source `releases`: the installed programs and, with `read_releases`, the projects GitHub lists and the latest release of the installed ones."""
        entries = {name: packages.entry_for(None, name) for name in packages.installed_names(self._workspace_root)}
        errors: list[str] = []
        remotes: dict[str, RemoteStatus] = {}
        if read_releases:
            try:
                for status in discover_remote_projects().projects:
                    entries[status.entry.name] = status.entry
            except RuntimeError as exc:
                errors.append(self._t("inst_remote_unavailable", error=str(exc)))
        rows: list[LocalStatus] = []
        for name, entry in sorted(entries.items()):
            if not self._allowed(name):
                continue
            current = packages.installed(self._workspace_root, name)
            rows.append(LocalStatus(
                entry=entry,
                path=self._workspace_root / name,
                installed=current is not None,
                version=Version.from_string(current.version) if current else None,
            ))
            if read_releases and current is not None:
                try:
                    newest = release_download.latest_version(name)
                except InstallError as exc:
                    errors.append(localize(self._lang, exc.args[0] if exc.args else exc))
                    continue
                remotes[name] = RemoteStatus(entry=entry, version=Version.from_string(newest) if newest else None)
        return rows, remotes, tuple(errors)

    # -- Actual updater operations --------------------------------------
    @Slot(bool)
    def refresh(self, offline: bool) -> None:
        if self._busy:
            return
        self._set_busy(True, self.text("status_scanning"))
        self._append_activity(self.text("log_local_scan"))
        if self._packages:
            self._locals = self._package_rows(False)[0]
        else:
            local_discovery = discover_workspace(self._workspace_root)
            self._locals = [item for item in local_discovery.projects if self._allowed(item.entry.name)]
            for error in local_discovery.errors:
                if not error.startswith("workspace does not exist"):
                    self._append_activity(self._t("log_folder_ignored", detail=error))
        self._remotes = {}
        self._commits = {}
        self.projectsChanged.emit()
        self.summaryChanged.emit()
        self.selectionChanged.emit()
        self.deployOptionsChanged.emit()
        if offline:
            self._set_busy(False, self.text("status_ready_offline"))
            self._append_activity(self.text("log_offline_ready").format(projects=len(self._locals)))
            return
        self._status = self.text("status_checking_github")
        self.statusChanged.emit()
        self._append_activity(self.text("log_github_check"))

        def collect() -> None:
            if self._packages:
                self._remoteResult.emit(*self._package_rows(True))
                return
            try:
                discovery = discover_remote_projects()
                remotes = {status.entry.name: status for status in discovery.projects}
                errors: tuple[str, ...] = discovery.errors
            except RuntimeError as exc:
                remotes = fetch_all([status.entry for status in self._locals])
                errors = (self._t("inst_remote_unavailable", error=str(exc)),)
            local_by_name = {status.entry.name: status for status in self._locals}
            entries = {name: status.entry for name, status in local_by_name.items()}
            entries.update({name: status.entry for name, status in remotes.items()})
            combined = [
                local_by_name.get(name, LocalStatus(entry=entry, path=self._workspace_root / name, installed=False, version=None))
                for name, entry in entries.items()
                if self._allowed(name)
            ]
            # Installed projects at the same version as GitHub may still be behind it by commits.
            releases = current_policy().release_tags
            if releases:
                # what gets installed is the newest release tag, so it is what the window compares with
                apply_release_versions({item.entry.name: item.path for item in combined if item.installed}, remotes)
            same_version = {
                item.entry.name: item.path for item in combined
                if item.installed and item.version is not None
                and (remote := remotes.get(item.entry.name)) is not None and remote.version is not None
                and not item.version < remote.version and not remote.version < item.version
            }
            self._commits = commit_states(same_version, releases=releases)
            self._remoteResult.emit(combined, remotes, errors)

        def worker() -> None:
            try:
                collect()
            except Exception as exc:  # noqa: BLE001 - whatever fails, the window must leave "busy"
                self._remoteResult.emit(list(self._locals), {}, (self._t("inst_remote_unavailable", error=str(exc)),))

        threading.Thread(target=worker, daemon=True, name="eh3d-updater-github").start()

    @Slot(str, bool)
    def performSelected(self, action: str, skip_build: bool) -> None:
        if self._busy:
            return
        selected = next((item for item in self._locals if item.entry.name == self._selected), None)
        if selected is None:
            self._append_activity(self.text("msg_select_project_first"))
            return
        if action == "install" and selected.installed:
            self._append_activity(self.text("msg_already_installed").format(name=selected.entry.name, path=selected.path))
            return
        if action == "update" and not selected.installed:
            self._append_activity(self.text("msg_not_installed_yet").format(name=selected.entry.name))
            return
        verb = self.text("action_installing" if action == "install" else "action_updating")
        self._start_operation(skip_build)
        self._set_busy(True, self.text("status_action_progress").format(verb=verb, name=selected.entry.name))
        self._append_activity(self.text("log_action_started").format(verb=verb, name=selected.entry.name))

        def worker() -> None:
            def report(phase: str, detail: object) -> None:
                self._operationCheckpoint.emit(phase, detail, "")

            self._actionResult.emit(selected.entry.name, self._run_guarded(selected.entry, self._known_entries(), skip_build, report))

        threading.Thread(target=worker, daemon=True, name="eh3d-updater-action").start()

    def _run_action(self, entry, known: dict, skip_build: bool, report) -> list:   # noqa: ANN001 - ProjectEntry, ProgressCallback
        """One install or update, from the source in force. A release comes built, so there is no build step to skip."""
        if self._releases:
            return [release_download.install(entry.name, self._workspace_root, progress=report)]
        if self._packages:
            return [packages.install(entry.name, packages.packages_root(), self._workspace_root, progress=report)]
        return install_with_dependencies(entry, self._workspace_root, known, build=not skip_build, progress=report)

    def _run_guarded(self, entry, known: dict, skip_build: bool, report) -> list:   # noqa: ANN001 - ProjectEntry, ProgressCallback
        """`_run_action` for a thread of the window: whatever breaks becomes a failed result, so the window leaves "busy" and a batch goes on."""
        try:
            return self._run_action(entry, known, skip_build, report)
        except Exception as exc:  # noqa: BLE001 - see above
            return [InstallResult(False, coded("action_broke", name=entry.name, error=f"{type(exc).__name__}: {exc}"[:300]))]

    def _known_entries(self) -> dict:
        """Every project the window knows (local scan and GitHub listing), by name: what `depends_on` is resolved against."""
        known = {item.entry.name: item.entry for item in self._locals}
        known.update({name: status.entry for name, status in self._remotes.items()})
        return known

    def preview_lines(self, selected: LocalStatus) -> list[str]:
        """What updating the project would bring, as activity lines in the window's language.
        Fetches the candidate commit and changes nothing in the checkout."""
        name = selected.entry.name
        if self._packages:
            try:
                if self._releases:
                    version, files = release_download.check(name)
                else:
                    release = packages.find_release(packages.packages_root(), name)
                    version, files = release.version, packages.check_release(release)
            except (InstallError, OSError) as exc:
                reason = localize(self._lang, exc.args[0] if exc.args else exc)
                return [self._t("log_preview_failed", name=name, reason=reason)]
            return [self._t("pkg_preview_result", name=name, version=version, count=len(files), installed=str(selected.version))]
        try:
            preview = preview_update(selected.entry, self._workspace_root)
        except InstallError as exc:
            reason = localize(self._lang, exc.args[0] if exc.args else exc)
            return [self._t("log_preview_failed", name=name, reason=reason)]
        lines = [
            self._t(
                "log_preview_result", name=name, commit=preview.commit[:12], author=preview.author,
                installed=preview.installed_version, version=preview.version, signature=preview.signature,
            )
        ]
        if preview.changed_scripts:
            lines.append(self._t("log_preview_scripts", name=name, scripts=", ".join(preview.changed_scripts)))
        else:
            lines.append(self._t("log_preview_no_scripts", name=name))
        return lines

    @Slot()
    def previewSelected(self) -> None:
        if self._busy:
            return
        selected = self._selected_status()
        if selected is None:
            self._append_activity(self.text("msg_select_project_first"))
            return
        if not selected.installed:
            self._append_activity(self.text("msg_not_installed_yet").format(name=selected.entry.name))
            return
        self._set_busy(True, self._t("log_preview_started", name=selected.entry.name))
        self._append_activity(self._t("log_preview_started", name=selected.entry.name))

        def worker() -> None:
            try:
                lines = self.preview_lines(selected)
            except Exception as exc:  # noqa: BLE001 - e.g. git missing from PATH: the window must leave "busy"
                lines = [self._t("log_preview_failed", name=selected.entry.name, reason=str(exc))]
            self._logLines.emit(lines)

        threading.Thread(target=worker, daemon=True, name="eh3d-updater-preview").start()

    def restore_result(self, selected: LocalStatus) -> list[str]:
        """Puts the newest kept previous installation back; the lines to show."""
        name = selected.entry.name
        if self._packages:
            result = packages.restore(name, self._workspace_root)
            return [self._t("log_restore_finished", name=name, message=localize(self._lang, result.message))]
        if not list_backups(self._workspace_root, name).get(name):
            return [self._t("msg_no_backup", name=name)]
        result = restore_backup(name, self._workspace_root)
        return [self._t("log_restore_finished", name=name, message=localize(self._lang, result.message))]

    @Slot()
    def restoreSelected(self) -> None:
        if self._busy:
            return
        selected = self._selected_status()
        if selected is None:
            self._append_activity(self.text("msg_select_project_first"))
            return
        if not selected.installed:
            self._append_activity(self.text("msg_not_installed_yet").format(name=selected.entry.name))
            return
        self._set_busy(True, self._t("log_restore_started", name=selected.entry.name))
        self._append_activity(self._t("log_restore_started", name=selected.entry.name))

        def worker() -> None:
            try:
                lines = self.restore_result(selected)
            except Exception as exc:  # noqa: BLE001 - the window must leave "busy" whatever fails
                lines = [self._t("log_restore_finished", name=selected.entry.name, message=str(exc))]
            self._restoreDone.emit(selected.entry.name, lines)

        threading.Thread(target=worker, daemon=True, name="eh3d-updater-restore").start()

    @Slot(object)
    def _on_log_lines(self, lines: object) -> None:
        for line in list(lines):  # type: ignore[call-overload]
            self._append_activity(line)
        self._set_busy(False, self.text("status_ready"))

    @Slot(str, object)
    def _on_restore_done(self, name: str, lines: object) -> None:
        for line in list(lines):  # type: ignore[call-overload]
            self._append_activity(line)
        self._set_busy(False, self.text("status_ready"))
        self.refresh(False)

    @Slot(str, bool)
    def performBatch(self, action: str, skip_build: bool) -> None:
        """Run one operator-confirmed, sequential batch of safe actions.

        This is intentionally not background auto-maintenance. The user has
        explicitly selected Install-all-missing or Update-all-outdated in the
        GUI, and every child action still uses the same clone/fetch,
        anti-rollback and non-versioning build-test path as a single action.
        A failed project is recorded but does not prevent independent later
        projects from being checked, giving the operator a complete batch
        report without sacrificing any repository's fail-closed guardrails.
        """
        if self._busy:
            return
        if not self._batch_allowed():
            self._append_activity(self.text("msg_batch_not_allowed"))
            return
        if action == "install":
            targets = [item for item in self._locals if not item.installed]
        elif action == "update":
            targets = [
                item for item in self._locals
                if _state_key(item, self._remotes.get(item.entry.name), self._commits.get(item.entry.name)) in _UPDATABLE_STATES
                and not is_running_checkout(self._workspace_root / item.entry.name)
            ]
        else:
            return
        if not targets:
            self._append_activity(self.text("msg_batch_nothing_to_do"))
            return

        verb = self.text("action_installing" if action == "install" else "action_updating")
        self._start_operation(skip_build, batch_total=len(targets))
        self._set_busy(True, self._t("status_batch_progress", verb=verb, total=len(targets)))
        self._append_activity(self._t("log_batch_started", verb=verb, total=len(targets)))

        known = self._known_entries()

        def worker() -> None:
            outcome: list[object] = []
            for index, selected in enumerate(targets, start=1):
                self._batchProject.emit(index, len(targets), selected.entry.name)

                def report(phase: str, detail: object, *, position: int = index, total: int = len(targets), name: str = selected.entry.name) -> None:
                    self._operationCheckpoint.emit(phase, detail, f"[{position}/{total}] {name}: ")

                if action == "install" and not self._packages and (self._workspace_root / selected.entry.name).is_dir():
                    continue  # a project installed earlier in this batch as the dependency of another one
                outcome.extend(self._run_guarded(selected.entry, known, skip_build, report))
            self._actionResult.emit(self._t("batch_result_name", total=len(targets)), outcome)

        threading.Thread(target=worker, daemon=True, name="eh3d-updater-batch").start()

    # a property, not a slot: the panel has to follow the selection and the language
    @Property(str, notify=selectionChanged)
    def selectedNotes(self) -> str:
        selected = next((item for item in self._locals if item.entry.name == self._selected), None)
        if selected is None:
            return self.text("note_default")
        entry = selected.entry
        tech = f"\n{self.text('note_tech').format(tech=', '.join(entry.tech))}" if entry.tech else ""
        return f"{entry.notes or self.text('notes_empty')}{tech}\n{self.text('note_build').format(build=entry.note or self.text('build_empty'))}"

    # -- Worker completions ----------------------------------------------
    @Slot(object, object, object)
    def _on_remote_result(self, locals_: object, remotes: object, errors: object) -> None:
        self._locals = list(locals_)  # type: ignore[arg-type]
        self._remotes = dict(remotes)  # type: ignore[arg-type]
        error_list = tuple(errors)  # type: ignore[arg-type]
        self.projectsChanged.emit()
        self.summaryChanged.emit()
        self.selectionChanged.emit()
        self.deployOptionsChanged.emit()
        self._set_busy(False, "; ".join(error_list[:2]) if error_list else self.text("status_ready"))
        self._append_activity(self.text("log_github_ready").format(projects=len(self._locals)))

    @Slot(str, object)
    def _on_action_result(self, name: str, results: object) -> None:
        outcome = list(results)  # type: ignore[arg-type]
        ok = all(result.ok for result in outcome)
        self._finish_operation(ok, outcome)
        self._set_busy(False, self.text("status_ready"))
        result_key = "log_result_ok" if ok else "log_result_failed"
        self._append_activity(self.text("log_action_finished").format(name=name, result=self.text(result_key)))
        self.refresh(False)

    @Slot(str, object, str)
    def _on_operation_checkpoint(self, phase: str, message: object, prefix: str) -> None:
        # Rendered here, in the language the window has now.
        detail = prefix + localize(self._lang, message)
        step_index = next((index for index, step in enumerate(self._operation_steps) if step["id"] == phase), None)
        if step_index is None:
            return
        self._active_phase = phase
        for index, step in enumerate(self._operation_steps):
            if index < step_index and step["state"] != "skipped":
                step["state"] = "done"
            elif index == step_index and step["state"] != "skipped":
                step["state"] = "active"
        self._operation_steps[step_index]["detail"] = detail
        if self._batch_total > 1:
            phase_fraction = step_index / max(len(self._operation_steps) - 1, 1)
            self._operation_progress = int(((self._batch_current - 1 + phase_fraction) / self._batch_total) * 100)
        else:
            self._operation_progress = int((step_index / len(self._operation_steps)) * 100)
        self._append_activity(f"[{step_index + 1}/{len(self._operation_steps)}] {detail}")
        self.operationChanged.emit()

    @Slot(int, int, str)
    def _on_batch_project(self, current: int, total: int, name: str) -> None:
        self._batch_current = current
        self._batch_total = total
        self._batch_project = name
        self._active_phase = "preflight"
        for step in self._operation_steps:
            if step["state"] != "skipped":
                step["state"] = "pending"
                step["detail"] = self.text("checkpoint_waiting")
        if self._operation_steps:
            self._operation_steps[0]["state"] = "active"
        self._operation_progress = int(((current - 1) / total) * 100)
        self._append_activity(self._t("log_batch_project", current=current, total=total, name=name))
        self.operationChanged.emit()

    def _start_operation(self, skip_build: bool, *, batch_total: int = 1) -> None:
        steps = [
            ("preflight", "checkpoint_preflight"),
            ("source", "checkpoint_source"),
            ("validation", "checkpoint_validation"),
            ("build", "checkpoint_build_skipped" if skip_build else "checkpoint_build"),
            ("complete", "checkpoint_complete"),
        ]
        self._operation_steps = [
            {
                "id": phase,
                "label": self.text(label),
                "detail": self.text("checkpoint_waiting"),
                "state": "skipped" if phase == "build" and skip_build else "pending",
            }
            for phase, label in steps
        ]
        self._operation_progress = 0
        self._active_phase = "preflight"
        self._operation_visible = True
        self._batch_current = 1
        self._batch_total = batch_total
        self._batch_project = ""
        self.operationChanged.emit()

    def _finish_operation(self, ok: bool, outcome: list[object]) -> None:
        failed_step = next((result for result in outcome if not result.ok), None)
        if ok:
            for step in self._operation_steps:
                if step["state"] != "skipped":
                    step["state"] = "done"
            self._active_phase = "complete"
            self._operation_steps[-1]["detail"] = self.text("checkpoint_complete_detail")
            self._operation_progress = 100
        else:
            active = next((step for step in self._operation_steps if step["state"] == "active"), self._operation_steps[0])
            active["state"] = "failed"
            active["detail"] = localize(self._lang, failed_step.message) if failed_step is not None else self.text("checkpoint_failed")
            self._active_phase = active["id"]
        for result in outcome:
            for note in getattr(result, "notes", []):
                self._append_activity(localize(self._lang, note))
            output = getattr(result, "output", "")
            if output:
                lines = [line.strip() for line in output.splitlines() if line.strip()]
                for line in lines[-4:]:
                    self._append_activity(f"  {line[:180]}")
        self.operationChanged.emit()

    def _set_busy(self, busy: bool, status: str) -> None:
        self._busy = busy
        self._status = status
        self.busyChanged.emit()
        self.statusChanged.emit()

    def _append_activity(self, text: str) -> None:
        line = text.replace("\n", " ")
        self._activity.append(line)
        _GUI_LOGGER.info(line)
        self.activityChanged.emit()

    def _selected_status(self) -> LocalStatus | None:
        return next((item for item in self._locals if item.entry.name == self._selected), None)


def _set_windows_app_id() -> None:
    """Gives the process its own identity on Windows, so the taskbar shows this window's icon and not the one of Python."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ElectroHobby3D.EH3D.Updater")
        except (AttributeError, OSError):
            pass


def launch_qt_gui(workspace_root: Path) -> int:
    """Launch the QML desktop application and return its Qt event-loop code."""
    log_path = _setup_file_logging()
    _set_windows_app_id()
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    app.setApplicationName("EH3D-UPDATER")
    app.setApplicationDisplayName("EH3D Updater")
    # Windows receives a native .ico rendered from the official SVG identity
    # asset. The SVG is a safe fallback for a fresh source checkout where the
    # generated ICO has not yet been produced.
    # The icons live inside the package, so they are there also when it is installed (by another tool, from git) and not run from its own folder.
    assets = Path(__file__).with_name("assets")
    icon = assets / "EH3D_UPDATER_ICON.ico"
    if not icon.is_file():
        icon = assets / "EH3D_UPDATER_ICON.svg"
    app.setWindowIcon(QIcon(str(icon)))
    engine = QQmlApplicationEngine()
    bridge = UpdaterBridge(workspace_root, log_path)
    engine.rootContext().setContextProperty("backend", bridge)
    qml_path = Path(__file__).with_name("qml") / "Main.qml"
    engine.load(QUrl.fromLocalFile(str(qml_path)))
    if not engine.rootObjects():
        return 1
    # The window is given the icon itself as well, so it does not depend on the application-wide one being picked up.
    for window in engine.rootObjects():
        if hasattr(window, "setIcon"):
            window.setIcon(app.windowIcon())
    code = app.exec()
    # The windows go first, while the bridge their bindings read still exists: the other way round every binding of the window reads a null `backend` while it closes and the
    # console fills with "Cannot read property ... of null".
    for window in engine.rootObjects():
        window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    del engine
    del bridge
    return code


def launch_qt_shot(request: shot.ShotRequest) -> int:
    """Open the window at the size asked, wait, save what it drew as a PNG file and close; the exit code is 0 when the file was written and 1 when it was not.

    The window keeps no settings and writes no log, asks nothing of GitHub and shows an empty workspace (or the folder of `--workspace`), so a run
    leaves nothing of the person's changed and the picture holds no folder of theirs. The arguments and the file to write are checked before, by `main.take_picture`.
    """
    _set_windows_app_id()
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    app.setApplicationName("EH3D-UPDATER")
    app.setApplicationDisplayName("EH3D Updater")
    assets = Path(__file__).with_name("assets")
    icon = assets / "EH3D_UPDATER_ICON.ico"
    if not icon.is_file():
        icon = assets / "EH3D_UPDATER_ICON.svg"
    app.setWindowIcon(QIcon(str(icon)))
    width, height = request.size
    outcome = {"code": shot.EXIT_FAILED}
    with tempfile.TemporaryDirectory(prefix="eh3d-updater-shot-") as empty_workspace:
        root = request.workspace if request.workspace is not None else Path(empty_workspace)
        label = None if request.workspace is not None else "~/EH3D"
        engine = QQmlApplicationEngine()
        bridge = UpdaterBridge(root, None, ephemeral=True, lang=request.lang, workspace_label=label)
        engine.rootContext().setContextProperty("backend", bridge)
        # the window opens in a normal state at the size asked, not maximized; the smallest size it keeps is lowered when the picture is smaller than that
        engine.setInitialProperties({
            "visibility": 2,
            "width": width,
            "height": height,
            "minimumWidth": min(width, 1100),
            "minimumHeight": min(height, 680),
        })
        engine.load(QUrl.fromLocalFile(str(Path(__file__).with_name("qml") / "Main.qml")))
        windows = engine.rootObjects()
        if not windows:
            print("error: the picture could not be taken: the window did not open", file=sys.stderr)
            return shot.EXIT_FAILED
        window = windows[0]
        if hasattr(window, "setIcon"):
            window.setIcon(app.windowIcon())

        def take_picture() -> None:
            try:
                # the root object is a plain QWindow for Python; the picture is asked of the Qt Quick window it is
                image = wrapInstance(getCppPointer(window)[0], QQuickWindow).grabWindow()
            except Exception as exc:  # the run must end with its reason, not wait for the patience to run out
                print(f"error: the picture could not be taken: {exc}", file=sys.stderr)
                app.exit(shot.EXIT_FAILED)
                return
            if image.isNull():
                print("error: the picture could not be taken: the window gave no picture", file=sys.stderr)
            elif request.output.exists() and not request.replace:
                print(f"error: the picture could not be taken: {request.output} exists; give --replace to write over it", file=sys.stderr)
            elif not image.save(str(request.output), "PNG"):
                print(f"error: the picture could not be taken: {request.output} could not be written", file=sys.stderr)
            else:
                outcome["code"] = shot.EXIT_WRITTEN
            app.exit(outcome["code"])

        def give_up() -> None:
            print("error: the picture could not be taken: the picture did not come back from the window", file=sys.stderr)
            app.exit(shot.EXIT_FAILED)

        QTimer.singleShot(request.wait_ms, take_picture)
        QTimer.singleShot(request.wait_ms + shot.PATIENCE_MS, give_up)
        app.exec()
        for root_object in engine.rootObjects():
            root_object.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        del engine
        del bridge
    return outcome["code"]
