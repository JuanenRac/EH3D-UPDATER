# Changelog

All notable changes to this project are documented here.

## [Unreleased]

## [0.1.8] - Installations that ask first, keep your work and survive a cut

**Safety:** `install` and `update` ask before they touch anything, an update is refused when a checkout holds work of yours, and the files you added to an installed release are carried to the new one.

**New:** `verify` compares an installed release with what it brought, `update --reinstall` puts the version in use in place again, and power cuts, cut answers and moved tags are told.

### Added

- **`verify <project>`** compares the files of an installed release with the list of what it brought, and **`update <project> --reinstall`** puts the version in use in place again, keeping what you added and setting the damaged copy aside.

### Changed

- **A build check without pytest ends with `tests=NOT_RUN`** in its last line instead of looking like a full pass.
- **After a power cut, an update is kept when its service merely does not answer** (nothing may have started it), and you are told it could not be checked; an error answer still puts the previous installation back.

### Fixed (robustness and wording)

- **The record of an installation is forced to disk** before it replaces the old one, and what a cut run left behind (`.staging-*`, old `.download-*`) is removed by the next installation.
- **A cut or unreadable answer from GitHub is a failed download** with its message, and an unexpected error no longer leaves the window busy.
- **A failed attempt is written in the evidence log** also when it is the first one or the download never started.
- **A release tag moved at the origin is said to have moved** instead of looking like a network failure, and a tag taken back there is not offered.
- **The answers of `restore-backup` are in the language of the window,** the Spanish texts have their accents, and the window names the folders it left out because of a broken manifest.
- **An empty or missing folder of releases points at `source --set releases`.**

### Security

- **`install` and `update` ask before they touch anything,** also with source checkouts: the question names the project and the folder. `--yes` (or `EH3D_UPDATER_ASSUME_YES=1`) answers it; without a terminal and without it nothing is installed. A script that ran them unattended needs the option now.

### Fixed

- **An update is refused when a checkout holds work of yours that a new copy would not have** (stashes, commits on branches of your own), and before it starts when the disk has no room for the replacement and the kept copy.
- **Files that stay only in the kept previous installation are named** after an update, instead of being left there without a word.
- **Files you added or changed inside an installed release are carried to the new release,** without replacing what the release itself changed; what is not carried is named.
- **The evidence log holds:** two runs at once no longer break the chain, a line cut by a power loss costs that line only, and a folder without a log is no longer reported as intact.
- **An attempt that is stopped (Ctrl+C) is recorded** in the evidence log.
- **`check` and the window compare against the release that would be installed** when only signed releases are, not against the tip of the branch.
- **The window** asks before closing while work is running, does not change folder in the middle of it, and says what an update left behind.
- **A repository with its own `test.sh` or `test.bat` changing is shown** in the preview with the other build files.
- **The READMEs and documents say that only a signed release is installed by default.**
- **`signature --set` and `source --set` fail (exit 1) when the choice could not be saved,** and a settings file that does not read is kept as `.unreadable` instead of being written over.
- **A damaged record of an installation from releases is no longer read as "not installed":** it is worked out from the version folders, and said.
- **`update` finishes or undoes a change that was cut half way before asking whether the project is installed.**
- **A release candidate tag such as `v1.2.0-rc1` is not taken for a release.**
- **The notes panel of the window follows the selected project and the language.**
- **`run.bat` returns the exit code of the program** and works from a checkout that was not installed.
- **The build scripts of a project no longer receive `GITHUB_TOKEN` or `GH_TOKEN`.**

## [0.1.7] - Local data kept through updates and honest check results

### Before updating

- An update with nothing new changes nothing, data written during the build reaches the new version, and check exits with 11 when it could not compare something. It has not been used for real work yet.

### Added

- **Installs from releases are in the evidence log:** each install, restore and refused release of a folder or of the GitHub releases is one line in `.eh3d-updater/evidence.jsonl` of the install folder, and `evidence` without `--workspace` reads that folder when the source is releases. A download that fails before the installation starts is not a line. Tried with releases made by the tests.

### Fixed

- **A repository with no build or test script can be installed when the person accepts it:** it is still refused by default, and with `validation_unavailable` set to `accept` it goes through the same staging clone and keeps the previous installation.
- **What is written while the new version is built reaches it:** local data is compared again just before the swap; if it is still changing, nothing is swapped.
- **Repeating an update with nothing new changes nothing,** so the earlier version is not pushed out of the kept installations.
- **A linked data folder stays a link** after an update, instead of becoming a copy.
- **A restore that is cut is undone at the next run,** with the same journal as an update.
- **`clean-backups` without `--keep` keeps the number of the setting `backups_to_keep`;** only `--keep 0` removes every kept installation. It says which folder it works on.
- **`check` no longer says that everything is up to date when it could not compare:** it names those programs and ends with 11.
- **A first installation that runs out of time leaves no folder behind.**
- **The output of a build or of git is read as UTF-8,** so a letter the code page does not have no longer hides it all.
- **On Windows a folder with `&` in its name can be checked.**
- **The project names are visible again at the normal size of the window:** at 1500x900 the Project column of the registry had no width left and the header words ran into each other. The name column now keeps a minimum width, the three side panels narrow with the window, a narrow table drops the stack and then the maturity and shows the two versions under the name, long state texts take two lines, the panels of buttons scroll when the window is low, and panel titles shrink instead of running over. A test measures the real window at four sizes; the picture of the README is now at the normal size.
- The number of tests in the eight READMEs, passed and skipped, was behind the code; the CI now compares it with what pytest reports.

### Added

- **A picture of the window in the README**, in the eight languages, written by the picture mode (`--shot`) of the program.

## [0.1.6] - Fixes and improvements

### Fixed

- **Arguments without `--cli` are a usage error (fix, changes behaviour):** `eh3d-updater status` opened the window and ignored the words. It now says which one is unexpected and ends with 2; `--help` and `--version` answer without `--cli`.

### Security

- **An Android app of a release is installed only when it names the certificate of the releases:** the certificate that the APK Signing Block declares (schemes v2, v3 and v3.1) must be the one of the published apps of EH3D; another certificate, or none that can be read, installs nothing and keeps the installed version. On by default: `require_apk_certificate` / `EH3D_UPDATER_REQUIRE_APK_CERTIFICATE` turns it off and `apk_certificate_sha256` / `EH3D_UPDATER_APK_CERTIFICATE_SHA256` names another certificate. The signature itself is checked by the phone, not by this tool. The published app 0.3.0 declares the certificate asked for; not tried on a phone.

### Changed

- **One word for one thing in the translations:** Spanish says "archivo" (it said "fichero" in places); Chinese says "机器" for the machine. The term the suite already used most was taken; no native speaker reviewed it.

## [0.1.5] - A new version that does not start goes back, and signed releases can be taken from GitHub

### Added

- **A new version that does not start does not stay:** a package is started (a short command of the program, with empty folders of its own and a time limit) before it takes its place; when it fails, the version in use stays and the new one is kept in `.failed/`. A git checkout is checked with the commands of the setting `start_checks` and the previous folder is put back, also after a run that was cut. Settings: `start_check`, `start_timeout_seconds` (60) and `start_checks`. Projects with no known check and packages of another system are not started. The built-in commands have been run against built Windows packages; on Linux and macOS they have not.
- **The signed releases can be taken from GitHub:** `source --set releases` downloads the signed record of a release and the files it names and installs them as from a folder; nothing without a valid signature is installed. The default source is still `packages`. Setting `download_timeout_s` (1800).

### Changed

- **The workflows are checked by zizmor, as advice:** `.github/workflows/zizmor.yml` calls the shared reusable workflow, pinned by its full commit; only a finding of high severity fails the run, and everything from low severity up is listed in the summary of the run.
- **No optional dependency on `hydra-umc-sdk`:** the journal of an interrupted update is part of this package and the `durable-journal` extra is gone. An entry written by the journal of the SDK is no longer read.
- **The health check of a project is asked only when its service answered before the update**, so a service that was not running no longer makes an update go back.

## [0.1.4] - A copy set aside goes back when an install fails, and strict signature policies tried end to end

### Fixed

- **A copy set aside goes back when the new one cannot take its place:** reinstalling a version that is kept from before moved the old copy aside first, and if the new one then could not be put there the version was no longer offered by `restore-backup`.

### Added

- **The strict signature policies tried from the command line to the disk, with keys the tests make:** `signature --set require` and `release`, install, update, an unsigned, foreign-signed or broken candidate that leaves the version in use as it was, and `restore-backup`; and an update from the folder of releases that fails at each of its steps. 9 new tests. The default policy does not change.

### Changed

- The README now starts with the name and e-mail of the author.

- **The job that reads the manifests of the suite asks for GitHub as its source (fix):** since the default source became a folder of signed releases, `status` on a runner stopped with "no folder of releases is set". The job now sets `EH3D_UPDATER_UPDATE_SOURCE=github`; 2 new tests.

- **No workflow runs on a timer any more:** the scheduled triggers (and the notice sent to the central dashboard, where there was one) are removed, so GitHub Actions only works on the software of this repository when it changes or when a person starts it.

## [0.1.3] - Install and update without GitHub, from a folder of signed releases

- **The tests no longer see an old `hydra-umc-sdk` installed in the Python of the computer (fix):** one found there turned the durable journal on in every test and made some fail. Only the checkout next to the repository, which a test adds to the path itself, can be imported by the tests. A test that runs only with that checkout still expected a failed health check to stay pending; it now expects what the program does, the previous version put back.

- **It installs and updates without GitHub, from a folder of signed releases (changes the default source):** the new setting `update_source` is `packages` unless it is set to `github` (a `source_base_url` that was already set keeps the git checkouts). The folder of releases (`packages_root`, by default the folder that holds this checkout) has the repositories with their `dist/release-X.Y.Z` folders, or a copy of the releases on a network share. A release is copied into a private staging folder and installed only when the signature of its record, the repository and version it names, the size and SHA-256 of every file and the signature of every package verify with the release key; a newer release that fails stops the update instead of an older one being taken. Releases go into `packages_install_dir` (by default `~/EH3D-Apps`), one folder per version, never over a source checkout, and a package that would write outside its folder, holds a link or unpacks to more than `packages_max_unpacked_mb` installs nothing. Tried with releases made and signed by the tests, and by installing two signed releases of the suite into a temporary folder; the installed programs were not run.
- **Nothing goes down a version unasked:** an older release is installed only with `--version X.Y.Z --allow-downgrade`; `restore-backup` puts the earlier installed version back in use.
- **New command `source`, and the others follow the source:** `source` shows and saves the source and the two folders; `status`, `check`, `install`, `update` (with `--preview`) and `restore-backup` work on the folder of releases. The window does the same, with its texts in the eight languages and the signature switch shown as always on; the older tkinter window only knows GitHub, so with the folder of releases it asks for PySide6 or the command line.

- **An update no longer loses the packaged releases of a project (fix):** the `dist` folder of a checkout, where its releases are kept, was not carried into the new installation, so it stayed only in the backup, which is removed when newer ones exist. It is now copied after the build of the candidate, and restoring an older installation takes with it the releases made since; 2 new tests.
- **Every code file carries the header of authorship with the mail of the author:** the name of the repository and the path of the file, the author with his mail and the licence; `tools/headers.py` writes it (`--write`) and `tools/ci_validate.py` fails on a code file without it.
- **The validation of the repository refuses the address of a real machine of the workshop:** `tools/ci_validate.py` (the shared copy) fails when a tracked file holds it and asks for an address of the documentation range (192.0.2.0/24).
- **A checkout newer than the newest signed release is kept until the next one:** with the default `release` policy, a project installed from the branch before the releases were signed, on a commit after the newest signed tag, is no longer refused by the protection against going back: the update says that it waits for the next signed release, changes nothing and is not an error, and installs the next signed release that comes after it. Messages in the eight languages; 1 new test.
- **Only signed releases are installed by default (security, changes what is installed):** the default policy installed the tip of the main branch, signed or not. The new default, `release`, installs only the newest release tag (`vX.Y.Z`) of a project, an annotated tag signed with the release key of the project (built in; `release_signers_file` names another allowed-signers file), checks that the version of the manifest is the one of the tag, and refuses a repository without such a tag. `warn` (the tip of the branch, with a warning) and `require` (the tip, only with a signed commit) can still be chosen with `signature --set`, the switch of the window (now "Install only signed releases") or `EH3D_UPDATER_REQUIRE_SIGNED` (`release`, `1` or `0`). The steps and the refusals are in the eight languages.
- **The source of the repositories is a setting:** `source_base_url` (or `EH3D_UPDATER_SOURCE_BASE`) clones and fetches from a mirror, an `https://` address or a folder of this computer, instead of GitHub, which stays the default; any other value is not used. With the default policy a mirror can only serve a signed release.
- **More tests:** release tags signed with real SSH keys, with another key, unsigned and lightweight, the version of the tag, a mirror in a folder and the setting of the source; the tests of the switch and of the warn mode follow the new default.

## [0.1.2] - Safer reading of manifests and downloads, and more tests

- **A damaged or hostile answer is refused instead of ending the scan, and local files keep any name (fixes):** a manifest with arrays nested without end or a number too long to read, or a version with thousands of digits, stopped the command with an internal error (it is now an invalid manifest of that one project); an answer cut in half ended the whole discovery of the projects (it is asked again and then reported for that project); extra parentheses hid a pattern that can backtrack for ever, such as `((a+))+`; and on Windows an update did not carry over a local file whose name has letters outside the code page, such as `ñ` or Japanese (it stayed only in the backup).
- **A version is only plain digits, a repository name cannot climb out of the workspace, and a pattern of alternatives cannot backtrack for ever (security):** `Version.from_string` took a sign, spaces, underscores and the digits of any script through `int()`; the version of a manifest took the digits of other scripts; the name of a manifest was only checked to be non-empty (it is now a repository name), and a file of the version or of a component with a drive (`C:\`) or a colon was taken as inside the repository; a pattern such as `(a|aa)+$` was run although it can take for ever, and is refused now like `(a+)+$`. 145 new tests cover them, the kept installations with hostile names, and the pattern limits.

- **The universal manifest accepts the record of the evidence:** the optional text field `evidence_record`, in which the maintainer writes what was tried on real hardware, is no longer refused as an unknown field, and an empty or non-text value is refused by name, as in the other updaters of the family.
- **Requirements with identifiers and tests that name them:** `docs/REQUIREMENTS.md` is the register of what the program must do, one row for each capability with an identifier (`EUPD-001` on), its state (planned, prototype, implemented or validated), how far it is (done, partial, pending or blocked), its evidence and the test that shows it; a capability that is not written names the test that will show it. `tests/test_requirements.py` reads the table and fails when a test does not exist, when a state does not agree with the progress or the evidence, when `docs/STATUS.md` does not say the same numbers, when a README does not link the documents or when a document holds a date or a private reference. The five documents of the family (`docs/SCOPE.md`, `docs/REQUIREMENTS.md`, `docs/STATUS.md`, `docs/NOT_YET.md` and `AGENTS.md`) are in the repository and are linked from the eight READMEs.
- The shared workflow checker (`tools/workflow_hygiene.py`) is the current one of the documentation hub: the filters under a trigger (branches, paths, types) are no longer read as events.

## [0.1.1] - Switch to require signed commits, signature command and clearer signature messages

- **A visible switch to require signed commits:** the window has a "Require signed commits" switch (the setting `signature_policy` of the settings file) with a line that says what each position does. It is off by default, so the updater still warns and installs an unsigned commit, as before; turned on, an unsigned or untrusted commit is refused before anything is built and nothing is installed. Choosing warn also clears the older `require_signed_commits` flag that would keep the strict mode on. When the environment variable `EH3D_UPDATER_REQUIRE_SIGNED` is set it wins, and the switch is shown but cannot change it. The text is in the eight languages and a choice is written to the activity log.
- **A `signature` command shows and sets the policy:** `eh3d-updater --cli signature` says whether an unsigned commit is installed with a warning or refused and how to change it; `signature --set require` (or `warn`) saves the choice, and it saves nothing when the environment variable decides.
- **The update preview says whether the commit is signed even when signatures are not required:** it now reads "not required, and the commit is signed and trusted" or "not required, and the commit is not signed: <reason>", so the choice of turning the switch on can be made with the facts in front of the person; the strict mode shows "accepted" or the reason for the refusal as before.
- **`status` prints the signature policy in force:** one line after the workspace root says `warn` or `require` and the command that changes it; the JSON output is unchanged.
- **The edge cases of the signature check have tests with no real key:** `tests/test_signature_edges.py` replaces git with a fake and covers a failing check with and without output, git that is missing or hangs, a failing status read, unknown trust with and without the setting, every other status, the expected fingerprint (signing key, primary key, spaces and case, none printed), the allowed-signers file handed to both git commands and the default mode never running git.

## [0.1.0] - Updates that can be refused without a version rise, a fault campaign and a command that no longer holds the update

- **An update that does not raise the version number can be refused:** the setting `require_version_bump` of the settings file (or the environment variable `EH3D_UPDATER_REQUIRE_VERSION_BUMP`) is off by default; when it is on, a candidate with the installed version and another commit is refused, in the eight languages, and nothing on disk changes.

- **An update that brings the same version number with another commit says so:** when the candidate has the version that is installed but a different commit, the update goes on as before and the progress shows a line with both commits and that the version number was not raised (in the 8 languages). Tested with a remote that adds a commit without a version change.

- **A command that never ends no longer holds the update:** git commands are stopped after `git_timeout_s` (600 s by default) and build or test scripts after `build_timeout_s` (1800 s by default), both settings of the saved preferences (0 means no limit), and the whole tree of processes the command started is stopped with it, not only the first one. Git no longer waits for a password on a terminal (`GIT_TERMINAL_PROMPT=0`), so a repository that asks for one fails at once. A stopped command is reported with the new message `inst_timed_out` in the eight languages and nothing is installed. Tests stop a sleeping command and its child, check the settings with wrong values and check the text in every language.

- **The optional journal dependency is fixed to a full commit:** `durable-journal` no longer follows a branch of the shared package, so an install is reproducible and runs reviewed code, as the updaters of the suite already do; a test fails if any git dependency is not a full commit hash.

- **A campaign of faults in an update (`tests/test_fault_campaign.py`):** the commands that an update runs against the fake GitHub of the tests are counted, and then a different one of them, chosen by a fixed seed, fails in two ways (it exits with an error, or the program cannot be started). Three new tests (458 in all) check that nothing escapes as an exception, that the installation is left at the old version or at the new one and never between, that its working tree stays clean, and that the next run without a fault finishes the update and leaves no staging folder. The tests that already existed break one named step at a time; this one tries a step chosen by seed. A first installation is not covered, because it clones from the official address. It has only run on a computer with a fake GitHub: no real update was interrupted.

- **The shared validation tools are updated:** the validator also runs the workflow and lessons checks of the suite with their latest rules, including a check to run before every push.
- **The CI validation checks the workflows and the lessons of past CI failures against a baseline:** `tools/workflow_hygiene.py` and `tools/lessons_lint.py` (copies of the shared tools) run in the validation, and only findings that are not in `tools/workflow_hygiene_baseline.json` and `tools/lessons_lint_baseline.json` fail it, so what exists today stays as it is and a new one is caught. `python tools/workflow_hygiene.py --root . --detail` and `python tools/lessons_lint.py --repo .` list the findings.

## [0.0.9] - Manifest contract, min_common and a picture mode for the window

- **The manifest contract is checked like in the other updaters:** `tests/test_manifest_contract.py` checks that this updater reads the fields every manifest carries and the optional ones none may refuse (`min_common` among them), compares its reader with the readers of the other updaters when they are next to this repository (skipped when they are not), and checks that `min_common` is read when it is a version, ignored when it is not and that a misspelled field is still refused.
- **A project that asks for a newer EH3D-COMMON than the installed one is told:** the `min_common` of a manifest is read into the project entry and `status` writes a warning on the error stream for every project whose minimum is above the installed EH3D-COMMON (or says that the installed version is not known). It only warns and never holds an update back; the setting `min_common_check` (or `EH3D_UPDATER_MIN_COMMON`) is `warn` by default and `off` turns it off. The reader is the same file as in the other updaters (`common_gate.py`), pinned by a digest test.
- **The test count of the README files is the one of the CI:** 455 tests pass and eleven more are skipped when a sibling checkout is missing.
- **A picture mode for the window:** `--shot FILE.png` (the window needs the `gui` extra) opens the window at the size of `--size WxH` (320 to 8192, 1500x900 by default) in the language of `--lang CODE`, waits `--wait MS` milliseconds (0 to 60000, 1500 by default), saves what it drew as a PNG file and closes by itself. An existing file is never replaced unless `--replace` is given, the window shows an empty workspace (or the folder of `--workspace DIR`), asks nothing of GitHub, reads no saved preference or profile and writes no settings and no log in this mode, the exit code is 0 when the file was written, 1 when it was not (also when the picture does not come back within 30 seconds) and 2 for wrong arguments. The arguments are read by plain Python with its tests, so the command line refuses them on a machine without a screen.
- **The manifest may carry `min_common`:** the oldest version of the shared contracts repository the project works with. The field is read when it is a version and ignored when it is not, never refused, and a misspelled name is still refused; nothing is decided by it yet (the same rule as the other updaters of the family).

## [0.0.8] - Trusted signatures bound to a key, former project names in manifests and the new icon

- **The test count of the README files is the one of the CI:** 422 tests pass and four more are skipped when a sibling checkout is missing.
- **A manifest may name the previous name of a renamed project:** the optional field `former_name` is accepted, so a renamed repository no longer fails the check of the manifests.
- **The window carries the new icon:** the icon files inside the package are the icon of the program, so the title bar and the task bar show it.
- **A signature must be trusted, and may be bound to one key:** a good signature by a key whose trust is unknown is refused unless `signature_accept_unknown_trust` is set, and `signature_expected_fingerprint` (or `EH3D_UPDATER_EXPECTED_FINGERPRINT`) requires the signing key to be a given one.
- **A checkout of another repository is not updated:** when the `origin` of a checkout is not the official repository of the project the update and the preview refuse with a clear message (`allow_foreign_origin` overrides it).
- **A failed health check undoes the update by itself:** the previous installation is put back, the failed one is kept as `<name>.failed-xxxxxxxx`, and an update always keeps at least one previous installation whatever `backups_to_keep` says.
- **The evidence log is described as what it is:** it detects accidents, not attacks, in the README in eight languages and in the command reference.
- **Brand:** Add the application icon and the logos of the program.
- **Shared checks updated:** the validator also compares the badge and the Version row of the README with the manifest, fails when one of its checks cannot run, and the CHANGELOG step of the workflow reads the base branch from the environment.
- **Answers from GitHub have a size limit:** an answer bigger than 8 MB is refused instead of filling the memory.
- **A manifest pattern that can backtrack for ever is refused:** a version pattern longer than 300 characters or with a repeat inside a repeat is rejected when the manifest is read, and a pattern already stored is read as an unknown version.
- **The CHANGELOG step of the workflow no longer expands the base branch inside the script:** the name goes through an environment variable.

## [0.0.7] - Closed signature policy, dependencies from the windows and a harder evidence log
- **A mistyped signature policy fails closed:** a value that is not recognised (`"required"`, `"on"`, a text instead of `true`, an unknown `EH3D_UPDATER_REQUIRE_SIGNED`) is treated as `require` and the install warns, in the eight languages, naming the value.
- **The windows install the sibling repositories a project needs:** a project with `depends_on` gets its missing siblings first, in order, from both windows and from "install all missing", as the command line already did.
- **A local file the new version starts to track no longer blocks the update:** the staging merge runs before the local data is carried over, the shipped file wins, and nested build folders and links are no longer copied.
- **A damaged evidence log never breaks an update:** a last line that is not an object or a byte that is not UTF-8 is tolerated when recording and reported by the chain check.
- **The windows leave the busy state when a background task fails:** the GitHub check, the preview and the restore report the error instead of freezing the window.
- **Files in a legacy codepage and bad version patterns are handled:** settings, manifests and the restore check tolerate non-UTF-8 bytes, a manifest with an invalid version regex is refused, and a pattern that cannot be applied reads as an unknown version.
- **The workflows are hardened:** every action is pinned by its commit with its version in a comment, and the checkouts keep no credentials.

## [0.0.6] - CI hardening and monthly dependency updates

- **Monthly dependency updates:** Dependabot opens one grouped pull request a month for the GitHub Actions and the Python dependencies.
- **A line for every change:** a pull request that changes code must add a line under `[Unreleased]` of this file (`tools/changelog_pr_check.py`; the label `no-changelog` skips it).
- **Shared checks updated:** the validator of the suite checks the text of the banner against the manifest and reads the files that git tracks.

## [0.0.5] - Full log on failures, oldest Python tested and evidence none accepted

- **A manifest that says `evidence: none` is accepted:** a project with no code yet declares that nothing has been shown to work, and the manifest parser takes that level as the shared status tool and the dashboard do, instead of refusing the repository. With a test.
- **A failed command names its log:** a `--cli` run that ends with a code other than 0 or 10, or with an unexpected error, finishes with `Full log: <path>` on the error output; the traceback of an unexpected error is in the log.
- **Tested on the oldest and the newest Python it promises:** the CI runs the tests without the window on Python 3.10 and 3.13, and `tools/test_python_minimum.py` reads every source with the grammar of the oldest version named in `pyproject.toml`.
- **The maturity is functional:** the manifest, the badge and the table of the eight README files say it, since it is used and tried with real files; the evidence stays as host tests.
## [0.0.4] - The folders that are left out are told, an install can be previewed, the command line keeps a log and a manifest may name its binary

- **The optional `binary` field of the manifest:** the file name of the executable a repository builds (letters, digits, dot, dash and underscore, no folder) is accepted by the parser in schema 1.0 and 1.1 and kept in `ProjectManifest.binary`; any other value is rejected.
- **`install --preview`:** shows what an installation would do (what is cloned from where, the siblings that are installed first, the signature policy and the build check) and changes nothing, like `update --preview`.
- **A log file for the command line:** every `--cli` run writes `cli_<time>.log` in the folder of the window's logs (command, every printed line, exit code); `--log-file FILE` chooses the file, `--no-log` writes none, `EH3D_UPDATER_LOG_DIR` moves the folder, and the oldest command-line logs are removed beyond twenty.

- **A program that is on the disk but is left out says so:** `status` and `check` print `IGNORED <folder>: <reason>` on the error output for each folder whose manifest is rejected, `status --json` gives them as `ignored` (`folder`, `reason`) and the summary line counts them, so a program no longer disappears from the table without a word.

## [0.0.3] - Weekly manifest checks, dependencies between repositories and a safer installation

- **The manifests of the whole suite are checked every week:** a CI job (on every push and once a week) reads the manifest of every repository with the parser of this tool and fails, listing them, when one is rejected or has no readable version.
- The README says what this tool is for: the computers of the people who develop the suite, by git. The CM5 of the workshop is updated by releases (`deploy/eh3d-update.py` of EH3D-SERVER).

- **`depends_on` (schema 1.1):** a manifest lists the sibling repositories its Cargo.toml reaches by path; `install` installs the missing ones first, in dependency order (a missing sibling or a cycle is an error). The CI of the repositories checks the list against their Cargo.toml.

- **The manifests of the suite are accepted:** `hardware_bound` (true or false), the roles `node` and `docs`, and the `mcu` target in a 1.0 manifest are valid, and a test reads every manifest of the repositories next to this one.
- **A repository without `build-test` is checked with its `test` script** (which never changes a version), so the programs of the suite can be installed and updated with the build check on.
- **A new installation whose check fails is removed** instead of staying as installed, and a version pattern with a single group that holds the whole `MAJOR.MINOR.PATCH` is read.

- **A test that does not depend on the machine:** the check of the update journal without the SDK sets its own state instead of relying on a sibling checkout being absent, so the 334 tests give the same result on any computer.

## [0.0.2] - The universal README, the live panel of the scripts and the layout checks of the repository

- **README in the universal layout, in eight languages:** the README has the same sections in the same order as the other repositories of the family (status, overview, architecture, features, security, interfaces, configuration, quick start, testing, structure, roadmap and known limits), with figures taken from the code and from the tests that were run. The Architecture and Repository Structure pictures are drawn from `docs/architecture.json` and `docs/structure.json` by `tools/make_architecture.py` and `tools/make_structure.py`, and the CI checks that they match.
- **The build, build-test and test scripts show a live panel:** a banner with the name and version, one line per step with its time, the number of tests that passed and a summary at the end, with the whole output kept in a log file. `test.sh` and `test.bat` run only the tests and never change the version; without `tools/pretty_run.py` the scripts behave as they always did.
- **The layout of the README is checked in the CI:** the validator runs `tools/universal_readme_check.py` and lists, as a warning, what differs from the universal layout of the README.
- **The window no longer fills the console with `Cannot read property ... of null` when it closes:** the windows are deleted before the object their bindings read, instead of the other way round.

- **The build scripts work when the python first on the PATH makes a venv with no activate script** (for example the python that ESP-IDF installs): the venv is made with the `py` launcher when there is one and its own python, or its folder first on the PATH, is used instead of the activate script.

## [0.0.1] - The updater of the EH3D ecosystem

- **Finds the EH3D repositories** through their `eh3d.project.json` manifests (ecosystem `EH3D`) on GitHub, with no token, and the local checkouts that sit next to each other in the workspace.
- **Installs and updates one project at a time, after a confirmation:** the replacement is cloned, merged without force and built and checked in a staging clone first; the live installation is only touched when that succeeds, and the previous one is kept as a backup that can be restored from the window.
- **Install all missing / Update all outdated** are separate, confirmed, sequential batch actions through the same safety path; nothing updates by itself.
- **An evidence log** of every attempt, checkable later for edited, removed or reordered lines, and an optional policy on signed commits.
- **A Qt Quick window in eight languages** (English, Spanish, French, Italian, German, Chinese, Japanese and European Portuguese) and a command line (`--cli`) that needs nothing but the standard library.
- 317 tests, run on Linux and Windows in CI, and a repository check of the manifest, the versions, the changelog and the eight README files.
