# =============================================================================
# EH3D-UPDATER - Optional commit-signature policy: signature.py
# Copyright (C) 2026 JuanenRac (Electro Hobby 3D) <electrohobby3d@gmail.com>
# GPL-3.0-or-later - see LICENSE
# =============================================================================
"""Signature policy: only signed releases by default, signed commits or a warning on request.

A compromised account or repository could push a commit that this tool would
then build and run, so the policy decides which revision may be installed:

* `release` (the default): the candidate is the newest release tag (`vX.Y.Z`)
  of the repository, never the tip of its branch, and that tag must carry an
  SSH signature made with the release key of EH3D (its public half is built
  into this tool, see `RELEASE_ALLOWED_SIGNERS`; `release_signers_file` names
  another allowed-signers file when the key changes). The version in the
  manifest of the tagged commit must be the version of the tag. A repository
  with no signed release tag is refused, and nothing in it is built.
* `warn`: the tip of the branch is installed even when the commit is not
  signed, and the window and the command line state in the steps that the
  revision is not signed. It has to be chosen explicitly.
* `require`: the candidate revision - the fresh clone's HEAD, or the fetched
  FETCH_HEAD of an update - must carry a valid signature BEFORE its manifest
  is read or anything in it is built. A refused candidate leaves the
  installed checkout untouched.

Require signatures in `~/.eh3d_updater_settings.json`:

    {"signature_policy": "require",
     "require_signed_commits": true,
     "allowed_signers_file": "/home/me/.config/eh3d/allowed_signers"}

A value that is not recognised (`"required"`, `"on"`, a text instead of
`true`) is treated as `require` and the install warns about it.

A signature that git can verify is accepted only when its status is `G`
(good and trusted). A good signature by a key whose trust is unknown (status
`U`, for example a GPG key that is in the keyring but was never certified) is
refused unless `"signature_accept_unknown_trust": true` is set. To bind the
signature to the owner of the repository, `"signature_expected_fingerprint"`
(or `EH3D_UPDATER_EXPECTED_FINGERPRINT`) names the fingerprint of the signing
key (or of its primary key); a commit signed by any other key is refused.
Without it every trusted key of the keyring or of the allowed-signers file
is accepted.

or with the environment variable `EH3D_UPDATER_REQUIRE_SIGNED=1` (and
`EH3D_UPDATER_ALLOWED_SIGNERS=<file>`). `allowed_signers_file` is the
OpenSSH allowed-signers file used for SSH-signed commits; GPG-signed
commits are checked against the user's own GPG keyring. The variable also
takes `release`; `0` chooses `warn`.
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .messages import coded
from .settings import load_settings, save_settings


#: The public half of the key that signs the releases of EH3D (the one published in RELEASE_KEY.md of EH3D-DOCS), as one line of an OpenSSH
#: allowed-signers file. The setting `release_signers_file` names another file when the key is changed.
RELEASE_ALLOWED_SIGNERS = "eh3d-release ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAILidTpyj1I0Eegn/A2tt+ATI9kbY74PhtPxKbQfszYHl\n"
#: The fingerprint of that key, for the messages.
RELEASE_KEY_FINGERPRINT = "SHA256:yUsqDokXpCjmjnMQZIe1rTF3a7xAejiP9KhRLI5hqKo"


@dataclass(frozen=True)
class SignaturePolicy:
    #: something must verify before anything is installed: a signed release tag (`release_tags`) or a signed commit
    required: bool = False
    allowed_signers_file: str | None = None
    #: "setting=value" of a policy value that is not recognised; the policy then fails closed (`required` is True) and the install says so
    invalid: str | None = None
    #: fingerprint the signing key must have (spaces and case ignored); None accepts any trusted key
    expected_fingerprint: str | None = None
    #: accept a good signature whose key trust is unknown (git status U)
    accept_unknown_trust: bool = False
    #: the candidate is the newest release tag, signed with the release key (the `release` mode, the default of `current_policy`)
    release_tags: bool = False
    #: the allowed-signers file of the release key; None uses the key built into this tool
    release_signers_file: str | None = None

    @property
    def mode(self) -> str:
        """"release" installs only a signed release tag, "require" refuses an unsigned commit, "warn" installs it and says so."""
        if self.release_tags:
            return "release"
        return "require" if self.required else "warn"


_ENV_ON = {"1", "true", "yes"}
_ENV_OFF = {"0", "false", "no"}
_ENV_RELEASE = {"release"}


def current_policy() -> SignaturePolicy:
    """The policy in force: the environment variables win over the saved
    settings, so a CI job or a one-off run can require signatures without
    touching the user's settings file.

    A value that is not recognised ("required", "on", a text where a boolean
    belongs...) never switches the protection off: the policy fails closed
    (signatures required) and `invalid` names the setting so the install warns."""
    settings = load_settings()
    invalid: str | None = None
    # nothing chosen: only a signed release is installed
    release = False
    env_raw = os.environ.get("EH3D_UPDATER_REQUIRE_SIGNED", "")
    env_required = env_raw.strip().lower()
    if env_required in _ENV_ON:
        required = True
    elif env_required in _ENV_OFF:
        required = False
    elif env_required in _ENV_RELEASE:
        required = release = True
    elif env_required:
        required, invalid = True, f"EH3D_UPDATER_REQUIRE_SIGNED={env_raw.strip()!r}"
    else:
        required = release = True
        mode = settings.get("signature_policy")
        if mode is not None:
            text = mode.strip().lower() if isinstance(mode, str) else None
            if text in MODES:
                required, release = text != "warn", text == "release"
            else:
                required, release, invalid = True, False, f"signature_policy={mode!r}"
        flag = settings.get("require_signed_commits")
        if flag is True:
            required, release = True, False
        elif flag is not None and flag is not False:
            required, release, invalid = True, False, invalid or f"require_signed_commits={flag!r}"
    signers = os.environ.get("EH3D_UPDATER_ALLOWED_SIGNERS") or settings.get("allowed_signers_file")
    fingerprint = os.environ.get("EH3D_UPDATER_EXPECTED_FINGERPRINT") or settings.get("signature_expected_fingerprint")
    expected = _normalize_fingerprint(fingerprint) if isinstance(fingerprint, str) else ""
    release_signers = settings.get("release_signers_file")
    return SignaturePolicy(
        required,
        signers if isinstance(signers, str) and signers else None,
        invalid,
        expected or None,
        settings.get("signature_accept_unknown_trust") is True,
        release,
        release_signers if isinstance(release_signers, str) and release_signers else None,
    )


def _normalize_fingerprint(value: str) -> str:
    """A fingerprint without spaces and in lower case (git prints GPG ones in upper case, SSH ones as `SHA256:...`)."""
    return "".join(value.split()).lower()


def unsigned_reason(repo: Path, revision: str, policy: SignaturePolicy) -> str | None:
    """None when `revision` carries a signature that verifies, otherwise why it does not (not signed, signed by a key that is not trusted, or git could not check).
    It does not depend on the policy mode: the warning of the default mode and the refusal of the strict one are built from it."""
    cmd = ["git"]
    if policy.allowed_signers_file:
        if not Path(policy.allowed_signers_file).is_file():
            return f"allowed signers file {policy.allowed_signers_file} does not exist"
        cmd += ["-c", f"gpg.ssh.allowedSignersFile={policy.allowed_signers_file}"]
    cmd += ["verify-commit", revision]
    try:
        result = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"could not run git verify-commit: {exc}"
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        return "candidate commit is not signed by a trusted key" + (f" ({detail[-1]})" if detail else "")
    return _trust_problem(repo, revision, policy)


def _trust_problem(repo: Path, revision: str, policy: SignaturePolicy) -> str | None:
    """`git verify-commit` succeeds for any good GPG signature, even by a key nobody certified, and says nothing about who owns the key. Ask git for the trust status
    (`%G?`) and the fingerprints (`%GF` of the signing key, `%GP` of its primary key): only status G passes (U only when the settings allow it), and when the policy names
    a fingerprint the signing key must be that one."""
    cmd = ["git"]
    if policy.allowed_signers_file:
        cmd += ["-c", f"gpg.ssh.allowedSignersFile={policy.allowed_signers_file}"]
    cmd += ["log", "-1", "--format=%G?%n%GF%n%GP", revision]
    try:
        result = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"could not run git log: {exc}"
    if result.returncode != 0:
        return f"could not read the signature status: {(result.stderr or result.stdout).strip()}"
    lines = result.stdout.splitlines() + ["", "", ""]
    status, signing_key, primary_key = lines[0].strip(), lines[1].strip(), lines[2].strip()
    if status != "G" and not (status == "U" and policy.accept_unknown_trust):
        return coded("sig_trust_unknown" if status == "U" else "sig_not_good", status=status or "?")
    if policy.expected_fingerprint:
        found = {_normalize_fingerprint(value) for value in (signing_key, primary_key) if value}
        if _normalize_fingerprint(policy.expected_fingerprint) not in found:
            return coded("sig_fingerprint_mismatch", expected=policy.expected_fingerprint, found=signing_key or primary_key or "?")
    return None


def verify_revision(repo: Path, revision: str, policy: SignaturePolicy) -> str | None:
    """None when `revision` is acceptable under `policy`, otherwise the reason it is refused. Only the strict mode refuses a commit; the warn mode accepts everything (the
    caller asks `unsigned_reason` to warn) and the release mode checks the release tag instead, with `release_candidate`."""
    if not policy.required or policy.release_tags:
        return None
    return unsigned_reason(repo, revision, policy)


_SSH_SIGNATURE = b"-----BEGIN SSH SIGNATURE-----"
# only a whole release number: `v1.2.0-rc1` sorts above `v1.2.0` in git's version order and is not a release
_RELEASE_NAME = re.compile(r"v[0-9]{1,9}(?:\.[0-9]{1,9}){2,3}")


def _release_order(tag: str) -> tuple[int, ...]:
    return tuple(int(part) for part in (tag[1:] + ".0").split(".")[:4])


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)


def _published_tags(repo: Path) -> dict[str, str] | None:
    """The release tags the origin has now, each with the object it names there; None when the origin cannot be asked."""
    try:
        listed = _git(repo, "ls-remote", "--tags", "origin")
    except (OSError, subprocess.TimeoutExpired):
        return None
    if listed.returncode != 0:
        return None
    found: dict[str, str] = {}
    for line in listed.stdout.splitlines():
        sha, _, ref = line.partition("\t")
        name = ref.strip().removeprefix("refs/tags/")
        if _RELEASE_NAME.fullmatch(name):
            found[name] = sha.strip()
    return found


def moved_release_tag(repo: Path) -> str | None:
    """The newest release tag that names something else at the origin than in this checkout, or None. `git fetch --tags` refuses to replace it."""
    published = _published_tags(repo)
    if not published:
        return None
    moved = []
    for name, sha in published.items():
        try:
            local = _git(repo, "rev-parse", "--verify", "--quiet", f"refs/tags/{name}")
        except (OSError, subprocess.TimeoutExpired):
            return None
        if local.returncode == 0 and local.stdout.strip() != sha:
            moved.append(name)
    return max(moved, key=_release_order) if moved else None


def release_candidate(repo: Path, policy: SignaturePolicy) -> tuple[str, str] | str:
    """The newest release tag of `repo` (`vX.Y.Z`, by version) and the commit it names, when the tag is an annotated tag that carries an SSH signature made with
    the release key; otherwise why it is refused (a coded message). Only the newest tag is taken: an older signed tag is never installed in its place, and a newer
    tag that is not signed stops the installation rather than being skipped."""
    try:
        listed = _git(repo, "tag", "--list", "v[0-9]*")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return coded("release_tag_unsigned", tag="?", reason=f"could not run git tag: {exc}")
    tags = [line.strip() for line in listed.stdout.splitlines() if _RELEASE_NAME.fullmatch(line.strip())] if listed.returncode == 0 else []
    published = _published_tags(repo)
    if published is not None:
        # a tag taken back at the origin stays in the checkout after a fetch: it is not offered any more
        tags = [name for name in tags if name in published]
    if not tags:
        return coded("release_no_tag")
    tag = max(tags, key=_release_order)
    try:
        kind = _git(repo, "cat-file", "-t", f"refs/tags/{tag}")
        raw = subprocess.run(["git", "cat-file", "tag", f"refs/tags/{tag}"], cwd=repo, capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return coded("release_tag_unsigned", tag=tag, reason=f"could not read the tag: {exc}")
    if kind.stdout.strip() != "tag" or raw.returncode != 0:
        return coded("release_tag_unsigned", tag=tag, reason="a lightweight tag carries no signature")
    # a GPG signature would be checked against the keyring of this computer, not against the release key: only an SSH signature is taken
    if _SSH_SIGNATURE not in raw.stdout:
        return coded("release_tag_unsigned", tag=tag, reason="the tag has no SSH signature")
    signers = policy.release_signers_file
    with tempfile.TemporaryDirectory(prefix="eh3d-release-key-") as folder:
        if signers is None:
            built_in = Path(folder) / "allowed_signers"
            built_in.write_text(RELEASE_ALLOWED_SIGNERS, encoding="utf-8")
            signers = str(built_in)
        elif not Path(signers).is_file():
            return coded("release_tag_unsigned", tag=tag, reason=f"the file of release signers {signers} does not exist")
        try:
            checked = _git(repo, "-c", f"gpg.ssh.allowedSignersFile={signers}", "verify-tag", tag)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return coded("release_tag_unsigned", tag=tag, reason=f"could not run git verify-tag: {exc}")
    if checked.returncode != 0:
        detail = (checked.stderr or checked.stdout).strip().splitlines()
        return coded("release_tag_unsigned", tag=tag, reason=detail[-1] if detail else f"git verify-tag ended with {checked.returncode}")
    commit = _git(repo, "rev-parse", f"refs/tags/{tag}^{{commit}}")
    sha = commit.stdout.strip() if commit.returncode == 0 else ""
    if not sha:
        return coded("release_tag_unsigned", tag=tag, reason="the tag does not name a commit")
    return tag, sha


MODES = ("release", "warn", "require")


def mode_locked_by_environment() -> bool:
    """True when `EH3D_UPDATER_REQUIRE_SIGNED` is set: it wins over the saved choice, so the switch of the window and `signature --set` cannot change what is in force."""
    return bool(os.environ.get("EH3D_UPDATER_REQUIRE_SIGNED", "").strip())


def save_policy_mode(mode: str) -> bool:
    """Saves the choice of the switch (`release`, `warn` or `require`) in the settings file.

    It writes `signature_policy` and also clears the older `require_signed_commits`, which would otherwise keep the strict mode on after the person chose `warn`.
    Any other value raises `ValueError` and nothing is saved."""
    if mode not in MODES:
        raise ValueError(f"signature mode must be one of {', '.join(MODES)}, not {mode!r}")
    return save_settings(signature_policy=mode, require_signed_commits=False)


def describe_policy(policy: SignaturePolicy) -> list[str]:
    """The lines that tell what the policy in force does, and how to change it. Used by `signature` and by the preview of an installation."""
    if policy.release_tags:
        key = policy.release_signers_file or f"the release key {RELEASE_KEY_FINGERPRINT}"
        lines = [f"Signatures: release (the default: only the newest release tag, signed with {key}, is installed; anything else is refused)."]
    elif policy.required:
        lines = ["Commit signatures: require (an unsigned or untrusted commit is refused and nothing is installed)."]
    else:
        lines = ["Commit signatures: warn (the tip of the branch is installed; an unsigned commit is installed and the steps say that it is not signed)."]
    if policy.invalid:
        lines.append(f"WARNING: the setting {policy.invalid} is not recognised and is treated as require.")
    if mode_locked_by_environment():
        lines.append("It is set by the environment variable EH3D_UPDATER_REQUIRE_SIGNED, which wins over the saved choice.")
    else:
        lines.append("Change it with `eh3d-updater --cli signature --set release` (or require, or warn), or with the switch of the window.")
    return lines
