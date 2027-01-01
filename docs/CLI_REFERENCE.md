# EH3D-UPDATER — CLI Reference

`eh3d-updater` defaults to a windowed Qt Quick GUI. Passing `--cli` switches
to the headless argparse CLI documented here, before the optional desktop
runtime is imported, so `--cli` mode works on a genuinely headless machine with
no Qt/PySide6 desktop runtime installed and no display. The `-h` blocks below
are the real help text of the installed CLI; the sample outputs after them are
illustrative of the shape, with made-up project names and versions.

## Usage

```
$ eh3d-updater --cli -h
usage: eh3d-updater --cli [-h] [--version] [--log-file FILE] [--no-log]
                          {status,install,update,check,clean-backups,restore-backup,signature,verify,evidence} ...

Detects, installs, and manually updates the EH3D ecosystem's own repositories
on this machine.

positional arguments:
  {status,install,update,check,clean-backups,restore-backup,signature,verify,evidence}
    status              Show what's installed, its version, and the latest
                        GitHub version of every project.
    install             Clone and build ONE project that isn't installed yet.
    update              Pull and rebuild ONE project that's already installed.
    check               Notify only: list what could be updated and change
                        nothing (exit code 10 when something can).
    clean-backups       Remove kept previous installations (and leftover
                        staging folders) beyond the newest N per project.
    restore-backup      Put the newest kept previous installation of ONE
                        project back in place (the current one is kept too).
    signature           Show whether only a signed release is installed
                        (release, the default), an unsigned commit is refused
                        (require) or installed with a warning (warn); --set
                        changes it.
    verify              Folder of releases only: check that the files of an
                        installed release are all there and unchanged.
    evidence            Verify the hash chain of the evidence log, optionally
                        exporting it as one JSON file.

options:
  -h, --help            show this help message and exit
  --version             show program's version number and exit
  --log-file FILE       Write the log of this run to FILE (default: a new
                        cli_<time>.log in ~/.eh3d_updater/logs, as the window
                        does).
  --no-log              Do not write a log file for this run.
```

```
$ eh3d-updater --cli --version
eh3d-updater 0.0.8
```

`install`/`update` are deliberately separate from `status` and always
take one explicit project name — there is no "update everything". A
fleet of real robots is not something to leave auto-updating
unattended: `status` shows what's outdated, a human picks what to
actually touch.

## Commands

### Where updates come from: `source`

By default the updater installs the **signed releases of a folder**, with no GitHub. `status`, `check`, `install`, `update` and
`restore-backup` then work on that folder and on the install folder (`--workspace` names another install folder).

```
eh3d-updater --cli source                                  # shows the choice in force and the folders
eh3d-updater --cli source --packages-root DIR              # the folder of releases
eh3d-updater --cli source --install-dir DIR                # where they are installed (default ~/EH3D-Apps)
eh3d-updater --cli source --set releases                   # the signed releases of GitHub
eh3d-updater --cli source --set github                     # back to the git checkouts (or --set packages)
eh3d-updater --cli update PROJECT --version X.Y.Z          # that release and not the newest
eh3d-updater --cli update PROJECT --version X.Y.Z --allow-downgrade   # needed to go back to an older one
eh3d-updater --cli update PROJECT --preview                # copies and checks the release, changes nothing
eh3d-updater --cli restore-backup PROJECT [--list]         # the version that was in use before
eh3d-updater --cli verify PROJECT                          # are the files of the installed release all there and unchanged?
eh3d-updater --cli update PROJECT --reinstall              # puts the version in use in place again; the damaged copy is set aside
```

A folder of releases holds `<folder>/<repository>/dist/release-X.Y.Z` or `<folder>/<repository>/release-X.Y.Z`. A release is installed only
with its signed record (`eh3d-release.json` and `eh3d-release.json.sig`); every file is checked against it, and every package and firmware
image against its own `.sig`. The exit codes are those of the other commands (0, 1, and 10 or 11 from `check`).

With the source `releases` the same files are taken from the GitHub releases of each repository: the signed record first, and only when its signature
is right the files it names, over HTTPS to GitHub hosts only. `download_timeout_s` (1800) limits the time of one file. `status` and `check` then
list only what is installed.

### A new version that does not start

A package is started before it takes its place; when it fails, the version in use stays and the new one is kept in `.failed/`. A git checkout is
checked after an update only when `start_checks` names its command. The settings are `start_check` (`false` or `off` switches it off),
`start_timeout_seconds` (60) and `start_checks` (`{"EH3D-NAME": ["program", "argument"]}`); `EH3D_UPDATER_START_CHECK` and
`EH3D_UPDATER_START_TIMEOUT` win over the first two. A project with no known check and a package built for another system are not started.

The sections below describe the commands with the source `github`.

### `status [--workspace PATH] [--offline] [--notes] [--json] [--profile NAME]`

```
$ eh3d-updater --cli status -h
usage: eh3d-updater --cli status [-h] [--workspace WORKSPACE] [--offline]
                                 [--notes] [--json] [--profile PROFILE]

options:
  -h, --help            show this help message and exit
  --workspace WORKSPACE
                        Workspace root to scan (default: this tool's own
                        parent directory).
  --offline             Skip the GitHub check - local state only.
  --notes               Also print each project's real notes (family/parent,
                        what's actually implemented, tech) below the table.
  --json                Machine-readable JSON instead of the human-readable
                        table (ignores --notes).
  --profile PROFILE     Only the projects of this station profile (default:
                        the profile selected in the settings).
```

Scans `--workspace` (or this tool's own parent directory by default) for
sibling folders that expose a valid `eh3d.project.json` — a folder
name alone is never enough to join the ecosystem — and, unless
`--offline`, checks each one's real published version on GitHub too.

For an installed project whose version equals GitHub's, `status` also runs one
`git ls-remote` against its `origin` and compares commits: the state is
`NEW COMMITS` when the remote has commits the checkout does not contain (the
version only moves on a release build, so a fix can be published without a
version change). `--json` adds `commit_state` to each project and
`new_commits_count` to the summary.

```
$ eh3d-updater --cli status --workspace /path/to/workspace --offline
Workspace root: /path/to/workspace
(--offline: not checking GitHub - showing local state only)
PROJECT         MATURITY     ROLE      STACK       LOCAL     GITHUB    STATE
----------------------------------------------------------------------------
DEMO-PROJECT-A  functional   service   python      1.2.3     -         installed (not checked)

1/1 installed, 0 outdated (GitHub not checked)
```

### `install <PROJECT-NAME> [--workspace PATH] [--no-build] [--profile NAME] [--preview]`

```
$ eh3d-updater --cli install -h
usage: eh3d-updater --cli install [-h] [--workspace WORKSPACE] [--no-build]
                                  [--profile PROFILE] [--preview]
                                  [--accept-unavailable-validation] [--yes]
                                  project

positional arguments:
  project               Exact project name (see `status` for the full list).

options:
  -h, --help            show this help message and exit
  --workspace WORKSPACE
                        Workspace root (default: this tool's own parent
                        directory).
  --no-build            Clone only - skip running the project's own build
                        script.
  --profile PROFILE     Refuse a project outside this station profile.
  --preview             Show what the installation would do (what is cloned
                        from where, what is installed first, the build check)
                        and change nothing.
```

`git clone`s the named project into `--workspace`, then runs its own
`build-test.sh`/`.bat` unless `--no-build` is given. A project name that
doesn't expose a valid manifest on GitHub is a real, reported failure —
never a silent no-op. With `--preview` nothing is cloned or changed: it prints
the clone it would make, the missing siblings it would install first, whether
unsigned commits are refused and whether the build check would run, and exits `0`:

```
$ eh3d-updater --cli install EH3D-EXAMPLE --preview
Preview of the installation of EH3D-EXAMPLE into /work (nothing is changed):
  - clone https://github.com/JuanenRac/EH3D-EXAMPLE into /work/EH3D-EXAMPLE (through a hidden staging folder, moved into place when the clone is accepted)
  - signatures: release, only the newest release tag signed with the release key is installed and anything else is refused (see `signature`)
  - the manifest of the clone must be valid and name this project
  - run the build check of the project (its build-test script, or else its test script); if it fails the new folder is removed
Nothing was changed. Run the same command without --preview to install.
```

A project name that doesn't expose a valid manifest on GitHub fails the same way:

```
$ eh3d-updater --cli install NOT-A-REAL-PROJECT
Unknown ecosystem project: 'NOT-A-REAL-PROJECT'
The project must expose a valid eh3d.project.json on GitHub.
$ echo $?
1
```

### `update <PROJECT-NAME> [--workspace PATH] [--no-build] [--profile NAME] [--preview]`

```
$ eh3d-updater --cli update -h
usage: eh3d-updater --cli update [-h] [--workspace WORKSPACE] [--no-build]
                                 [--profile PROFILE] [--preview] [--yes]
                                 project

positional arguments:
  project               Exact project name (see `status` for the full list).

options:
  -h, --help            show this help message and exit
  --workspace WORKSPACE
                        Workspace root (default: this tool's own parent
                        directory).
  --no-build            Pull only - skip running the project's own build
                        script.
  --profile PROFILE     Refuse a project outside this station profile.
  --preview             Show the candidate commit, its author, signature state
                        and the build/tool files it changes, then stop without
                        updating.
```

Fetches the remote candidate, validates its repository-owned
`eh3d.project.json` before modifying the checkout, rejects a candidate
whose semantic version is lower than the installed manifest (a candidate with
the same version and new commits is accepted), then builds and verifies it in
an isolated staging clone and promotes it with two directory renames; the
previous installation is kept as `<name>.backup-<8 hex digits>`. With
`--no-build` it performs a plain `git merge --ff-only` instead. The preflight
is deliberately manifest-based: a reachable Git commit is not automatically a
safe ecosystem update. `--ff-only` is deliberate and load-bearing: **a healthy
local checkout is never replaced**. A real local edit (this tool is meant to
also run on a developer machine) or a diverged branch makes the update fail
loudly — never a silent reset or a discarded change:

```
$ cd /path/to/workspace/SOME-PROJECT && git log --oneline -1
a1b2c3d local work in progress
$ eh3d-updater --cli update SOME-PROJECT
FAIL /path/to/workspace/SOME-PROJECT has uncommitted change(s) to real tracked file(s): ... - refusing to update; ...
$ cd /path/to/workspace/SOME-PROJECT && git log --oneline -1
a1b2c3d local work in progress   # unchanged
```

(Exercised for real in `tests/test_install.py`'s
`test_diverged_pull_fails_without_resetting_local_checkout`: a real
diverged git history is built, the fast-forward is proven to fail, and
`HEAD`/file content are proven byte-for-byte unchanged afterward. The separate
`test_refuses_a_remote_manifest_version_lower_than_the_installed_version`
proves that an otherwise fast-forwardable downgrade leaves `HEAD` unchanged.)

`--preview` looks before approving: it fetches the candidate and prints its
commit, author, the installed and candidate versions, the signature state under
the current policy, and which build or tool files (`build-test.*`, `build*.sh`,
`build*.bat`, `tools/`, `scripts/`) it changes — then stops without modifying
the checkout.

After a successful update the newest 2 previous installations of that project
are kept (the `backups_to_keep` setting changes the number) and older ones are
removed.

### `check [--workspace PATH] [--notify] [--quiet] [--profile NAME]`

```
$ eh3d-updater --cli check -h
usage: eh3d-updater --cli check [-h] [--workspace WORKSPACE] [--notify]
                                [--quiet] [--profile PROFILE]

options:
  -h, --help            show this help message and exit
  --workspace WORKSPACE
                        Workspace root (default: this tool's own parent
                        directory).
  --notify              Also show a desktop notification when updates are
                        available.
  --quiet               Print nothing when everything is up to date.
  --profile PROFILE     Only the projects of this station profile.
```

Notify only: lists the installed projects that GitHub has a newer version of,
or new commits at the same version, and **changes nothing**. It exits with
`10` when something can be updated, so a scheduled task (cron, Task Scheduler)
can notify a person while the rule that nothing is updated without approval
stays intact. `--notify` also shows a desktop notification (`notify-send` on
Linux, `osascript` on macOS, a PowerShell balloon on Windows).

### `clean-backups [--workspace PATH] [--keep N] [--dry-run]`

```
$ eh3d-updater --cli clean-backups -h
usage: eh3d-updater --cli clean-backups [-h] [--workspace WORKSPACE]
                                        [--keep KEEP] [--dry-run]

options:
  -h, --help            show this help message and exit
  --workspace WORKSPACE
                        Workspace root (default: this tool's own parent
                        directory).
  --keep KEEP           Previous installations to keep per project (default:
                        0).
  --dry-run             Only list what would be removed.
```

Removes the kept previous installations (`<name>.backup-<8 hex digits>`) beyond
the newest `N` of each project, and every hidden staging folder
(`.<name>.update-…`, `.<name>.clone-…`) that a run which died left behind. It
holds the workspace lock, so it can never run under an install, and first heals
any promotion that was interrupted.

### `restore-backup <PROJECT-NAME> [--workspace PATH] [--backup FOLDER] [--list]`

```
$ eh3d-updater --cli restore-backup -h
usage: eh3d-updater --cli restore-backup [-h] [--workspace WORKSPACE]
                                         [--backup BACKUP] [--list]
                                         project

positional arguments:
  project               Exact project name.

options:
  -h, --help            show this help message and exit
  --workspace WORKSPACE
                        Workspace root (default: this tool's own parent
                        directory).
  --backup BACKUP       Folder name of the backup to restore (default: the
                        newest).
  --list                Only list the kept previous installations of the
                        project.
```

Puts a kept previous installation back in place with the same guarantees as an
update: the installation being replaced is itself kept (as a new backup, so the
swap can be undone), nothing is deleted, a failure between the two renames puts
the original back, and the program running right now is never replaced.

### `signature [--set {release,warn,require}]`

```
$ eh3d-updater --cli signature -h
usage: eh3d-updater --cli signature [-h] [--set {release,warn,require}]

options:
  -h, --help            show this help message and exit
  --set {release,warn,require}
                        Save this choice in the settings file (the environment
                        variable EH3D_UPDATER_REQUIRE_SIGNED wins over it).
```

Shows the signature policy in force and how to change it. `release` (the
default) installs only the newest release tag (`vX.Y.Z`) of the project, and only
when it is an annotated tag signed with the release key of the project (built in;
`release_signers_file` names another allowed-signers file); a repository without
such a tag is refused, and the version of the manifest must be the one of the
tag. A checkout installed from the branch that is newer than the newest signed
release (installed before the releases were signed) is kept as it is: the update
says so, changes nothing, is not an error and installs the next signed release
that comes after it. `warn` installs the tip of the branch and the steps say when its commit is
not signed; `require` refuses an unsigned or untrusted commit before anything is
built and installs nothing. `--set` saves the choice as `signature_policy` in
the settings file and clears the older `require_signed_commits` flag, so
`--set warn` really turns the strict modes off. The window has the same switch
("Install only signed releases": on is `release`, off is `warn`). The
environment variable `EH3D_UPDATER_REQUIRE_SIGNED` (`release`, `1` for require,
`0` for warn) wins over the saved choice: while it is set, `--set` saves nothing
and exits with 1, and the switch of the window is shown but cannot change it.
`update --preview` shows the candidate in every mode, and `status` prints the
mode in force.

### `evidence [--workspace PATH] [--export FILE]`

```
$ eh3d-updater --cli evidence -h
usage: eh3d-updater --cli evidence [-h] [--workspace WORKSPACE]
                                   [--export FILE]

options:
  -h, --help            show this help message and exit
  --workspace WORKSPACE
                        Workspace root (default: this tool's own parent
                        directory).
  --export FILE         Write the entries and the verification result to FILE.
```

When the source is a folder of releases or the GitHub releases, the workspace of
this log is the install folder (also without `--workspace`), and installs,
restores and refused releases are written to it.

Every install, update and restore appends a line to
`<workspace>/.eh3d-updater/evidence.jsonl` with the time (UTC), updater
version, host, user, project, versions and commits before and after, and the
message. Each line carries the hash of the one before it and its own hash, so
an edited, removed or reordered line is detected. `evidence` verifies the chain
(exit `1` and a `PROBLEM` line per finding when it is broken) and, with
`--export`, writes the entries and the verdict as one JSON document.

The chain detects accidents, not attacks: it has no key and no outside anchor, so
someone who edits the files on purpose can rebuild it, and removing the last
lines (or the whole file) is not detected. It is a record against mistakes.

## Settings

`~/.eh3d_updater_settings.json` (written atomically) holds the remembered
choices: `lang`, `workspace_root`, `backups_to_keep` (default 2; an update always keeps at least 1),
`signature_policy` (`release`, the default: only the newest release tag signed with the release key is installed, see `signature`; `warn`: the tip of the branch is installed and an unsigned revision is told in the steps; `require`: an unsigned revision is refused; the older `require_signed_commits: true` means `require`; a value that is not recognised, such as `"required"` or `"on"`, is treated as `require` and the steps warn about it) / `allowed_signers_file`. A good signature is accepted only when git trusts its key (status `G`); `signature_accept_unknown_trust: true` also accepts a key of unknown trust (status `U`), and `signature_expected_fingerprint` (or `EH3D_UPDATER_EXPECTED_FINGERPRINT`) binds the signature to one key: the signing key or its primary key must have that fingerprint. `release_signers_file` names the allowed-signers file of the release tags (the release key of the project is built in). `source_base_url` (or `EH3D_UPDATER_SOURCE_BASE`) is where the repositories are cloned and fetched from, `<base>/<project>`: an `https://` address or a folder of this computer, for a mirror or a copy without internet (GitHub by default; any other value is not used). `allow_foreign_origin: true` lets a checkout whose `origin` is not the official repository be updated (refused by default). If the health check a project declares fails after an update, the previous installation is put back by itself and the failed one is kept as `<name>.failed-xxxxxxxx`. Station profiles:

```json
{
  "profiles": {"milling-bench": {"projects": ["EH3D-COMMON", "EH3D-CORE-LIBS"], "allow_batch": false}},
  "profile": "milling-bench"
}
```

A profile lists the projects a machine works with (empty or missing: all) and
whether the window's batch actions are allowed. `--profile NAME` (or the
`profile` setting) restricts `status`, `check`, `install` and `update` to it,
and the window follows the same profile. An undefined profile name is an error,
never "no restriction".

## Log file

Every `--cli` run is also written to `~/.eh3d_updater/logs/cli_<time>_<pid>.log`
(the folder of the window's `gui_*.log` files): the command, every line it
prints on the standard output (as INFO) and on the error output (as WARNING),
any unhandled exception, and the exit code. The newest twenty are kept.
`--log-file FILE` (before the command) names the file, `--no-log` writes none,
and `EH3D_UPDATER_LOG_DIR` moves the folder. A log that cannot be written is
skipped; the command still runs.

When a run ends with a code other than 0 or 10, or with an unexpected error, the last line on the error output is `Full log: <path>`; an unexpected error also leaves its traceback in the log.

## Exit codes

`status` exits `0` (even when projects are outdated — that's informational,
not a failure), or `1` for an undefined profile. `install`/`update` exit `1` on
any real failure (unknown project, failed clone/pull, failed build script) and
`0` on success; `install --preview` and `update --preview` exit `0` when they could describe the
candidate. `check` exits `0` when nothing can be updated, `10` when
something can and `11` when nothing was found to update but at least one program
could not be compared (no network, no release found, a state file that cannot be
read); those programs are named on the error output, also with `--quiet`.
`clean-backups` without `--keep` keeps the number of the setting
`backups_to_keep`; only `--keep 0` removes every kept installation. `clean-backups` exits `1` when another instance holds the
workspace; `restore-backup` exits `1` when it could not restore; `evidence`
exits `1` when the chain is broken.

## Network resilience

Every real GitHub request `status` makes (repository listing, manifest
fetch) retries up to 3 times with backoff for a genuinely transient
network failure (DNS/timeout/connection reset). A 403 or 429 that carries a
`Retry-After` of at most 60 seconds (GitHub's secondary rate limit) is waited
out and retried too; a longer wait, the hourly rate limit and every other HTTP
answer (404, 500, ...) are final and never retried. The repository listing is
asked for with `If-None-Match` and kept in `~/.eh3d_updater_repo_cache.json`:
an unchanged listing is answered with `304`, which does not count against the
hourly request quota. If the remote catalog itself is unreachable or malformed,
`status` falls back to local-only state with a `WARNING:` line instead of
crashing.

## GUI

The preferred desktop client is the Qt Quick/QML interface. It is supplied by
the optional `PySide6` extra and uses the same discovery and update services as
this CLI; see [QML Desktop GUI](QML_DESKTOP_GUI.md). `--cli` remains fully
stdlib-only for a headless machine. A Tkinter window can still appear only as a
temporary compatibility fallback when the optional Qt runtime is absent.

Running `eh3d-updater` with no arguments opens the QML desktop client.
On Windows, `run-gui.vbs` is the console-free double-click launcher; bare
`run.bat` delegates to it. The client provides a filterable project table,
explicit Install/Update actions, real in-window checkpoints and a language
selector (8 languages; the CLI itself stays English-only, since it's
meant to be scripted/piped). The text of every checkpoint and failure of an
install or update is shown in the selected language. Projects at the same
version as GitHub that have new commits show as `NEW COMMITS` and offer Update.
The window keeps its newest 20 log files under `~/.eh3d_updater/logs`.

To take a picture of the window without opening it by hand, run it with `--shot FILE.png`
(also `--size WxH`, `--wait MS`, `--lang CODE`, `--workspace DIR` and `--replace`; it needs the
`gui` extra). It opens at that size, saves the PNG, keeps no settings, asks nothing of GitHub,
writes no log and closes by itself. The exit code is 0 when the file was written, 1 when it was
not and 2 for wrong arguments.
