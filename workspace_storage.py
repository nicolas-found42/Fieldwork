"""Workspace lifecycle for the laptop server."""

import hashlib
import os
import plistlib
import secrets
import stat
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from workspace_keychain import KeychainError, WorkspaceKeychain


class StorageError(ValueError):
    pass


@dataclass(frozen=True)
class Workspace:
    path: Path
    description: dict

    def should_close(self):
        return False


def default_encrypted_image():
    return (
        Path.home()
        / "Library/Application Support/Fieldwork/Sales workspace.sparsebundle"
    )


def _disk(command, *args, password=None):
    try:
        result = subprocess.run(
            ["/usr/bin/hdiutil", command, *(str(arg) for arg in args)],
            input=password + b"\0" if password is not None else b"",
            capture_output=True,
            check=True,
            timeout=60,
        )
    except subprocess.CalledProcessError as exc:
        if b"Authentication error" in exc.stderr:
            raise StorageError(
                "The encrypted workspace could not be unlocked."
            ) from None
        lines = exc.stderr.decode(errors="replace").strip().splitlines()
        detail = f" ({lines[-1]})" if lines else ""
        raise StorageError(
            f"macOS could not {command} the workspace image{detail}."
        ) from None
    except (OSError, subprocess.TimeoutExpired):
        raise StorageError(f"macOS could not {command} the workspace image.") from None
    return result.stdout


def _disk_info(command, *args, password=None):
    output = _disk(command, *args, "-plist", password=password)
    try:
        return plistlib.loads(output)
    except (plistlib.InvalidFileException, ValueError):
        raise StorageError("macOS returned invalid workspace image metadata.") from None


def _create_image(image, private, password):
    with TemporaryDirectory(dir=private, prefix="create-") as temp:
        staged = Path(temp) / "Workspace.sparsebundle"
        _disk(
            "create",
            "-size",
            "16g",
            "-type",
            "SPARSEBUNDLE",
            "-fs",
            "APFS",
            "-volname",
            "Fieldwork",
            "-encryption",
            "AES-256",
            "-stdinpass",
            staged,
            password=password,
        )
        staged.chmod(0o700)
        if not _disk_info("isencrypted", staged).get("encrypted"):
            raise StorageError("The new workspace image did not report encryption.")
        if image.exists():
            raise StorageError("A workspace image already exists at that path.")
        staged.rename(image)


def _keychain_account(image, managed_account=None):
    digest = hashlib.sha256(os.fsencode(image)).hexdigest().encode("ascii")
    return (
        digest
        if managed_account is None
        else b"managed:" + managed_account + b":" + digest
    )


def _password(image, password_stdin, managed_account=None):
    if password_stdin:
        password = sys.stdin.buffer.readline(513).removesuffix(b"\n")
        if not password or len(password) > 512 or b"\0" in password:
            raise StorageError("Provide one workspace passphrase on standard input.")
        return password

    account = _keychain_account(image, managed_account)
    try:
        keychain = WorkspaceKeychain()
        password = keychain.get(account)
        if password is None:
            if image.exists():
                raise StorageError(
                    "The workspace key is missing from Keychain. Restore it, or unlock "
                    "a manually keyed image with --storage-password-stdin."
                )
            password = secrets.token_urlsafe(32).encode("ascii")
            keychain.add(account, password)
        return password
    except (KeychainError, OSError) as exc:
        raise StorageError(str(exc)) from None


def _prepare_mount(image, mount):
    # If a crash left this exact image mounted, lock it before attempting a fresh unlock.
    for mounted in _disk_info("info").get("images", []):
        if mounted.get("image-path") != str(image):
            continue
        if any(
            entity.get("mount-point") == str(mount)
            for entity in mounted.get("system-entities", [])
        ):
            _disk("detach", mount)
        else:
            raise StorageError(
                "Eject the workspace image from its other mount before opening it here."
            )

    mount.mkdir(mode=0o700, exist_ok=True)
    if mount.is_symlink() or mount.is_mount() or any(mount.iterdir()):
        raise StorageError("The workspace mount directory is already in use.")


def _check_index_paths(mount):
    volume = mount.stat().st_dev
    for suffix in ("", "-journal", "-wal", "-shm"):
        try:
            info = (mount / ("desk.sqlite3" + suffix)).lstat()
        except FileNotFoundError:
            continue
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_dev != volume
            or info.st_nlink != 1
        ):
            raise StorageError(
                "The workspace database must be a regular file inside the encrypted image."
            )


@contextmanager
def _mounted_workspace(image, mount, password):
    try:
        status = _disk_info(
            "attach",
            image,
            "-mountpoint",
            mount,
            "-stdinpass",
            "-nobrowse",
            "-noautoopen",
            password=password,
        )
    except StorageError:
        # Retry the safe stale-mount inspection when attach partially succeeded.
        if mount.is_mount():
            _prepare_mount(image, mount)
        raise

    try:
        if (
            not any(
                entity.get("mount-point") == str(mount)
                for entity in status.get("system-entities", [])
            )
            or not mount.is_mount()
        ):
            raise StorageError(
                "The encrypted image did not mount at the workspace path."
            )
        _check_index_paths(mount)
        yield Workspace(
            mount,
            {
                "kind": "encrypted",
                "label": "Encrypted workspace",
                "description": "The vault and index are stored in an encrypted Mac disk image.",
                "encrypted": True,
            },
        )
    finally:
        if mount.is_mount():
            _disk("detach", mount)


@contextmanager
def _locked_volume(encrypted_image):
    if sys.platform != "darwin":
        raise StorageError(
            "Encrypted workspace images require macOS. Select a local folder with --data."
        )
    import fcntl

    requested = Path(encrypted_image or default_encrypted_image()).expanduser()
    if requested.suffix != ".sparsebundle" or requested.is_symlink():
        raise StorageError("Choose a .sparsebundle workspace image path.")
    image = requested.resolve()
    private = image.parent / f".{image.stem}.fieldwork"
    private.mkdir(mode=0o700, parents=True, exist_ok=True)
    permissions = private.lstat()
    if (
        not stat.S_ISDIR(permissions.st_mode)
        or permissions.st_uid != os.getuid()
        or permissions.st_mode & 0o077
    ):
        raise StorageError(
            "The workspace needs an owner-only directory beside its encrypted image."
        )

    lock_fd = os.open(private / "lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock_fd, "rb+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise StorageError(
                "This encrypted workspace is open in another Fieldwork process."
            ) from None
        mount = private / "mounted"
        _prepare_mount(image, mount)
        yield image, private, mount


@contextmanager
def open_workspace(
    *,
    plaintext_path=None,
    encrypted_image=None,
    password_stdin=False,
    managed_account=None,
):
    """Open exactly one storage mode and keep its mount alive for the server lifetime."""
    if plaintext_path is not None:
        if encrypted_image is not None or password_stdin or managed_account is not None:
            raise StorageError(
                "Choose either a plaintext folder or an encrypted image."
            )
        root = Path(plaintext_path).expanduser().resolve()
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        yield Workspace(
            root,
            {
                "kind": "plaintext",
                "label": "Local workspace",
                "description": "Fieldwork stores this vault and index as regular local files.",
                "encrypted": False,
            },
        )
        return

    if managed_account is not None and (password_stdin or encrypted_image is None):
        raise StorageError(
            "A managed workspace requires its own Keychain-backed image."
        )
    with _locked_volume(encrypted_image) as (image, private, mount):
        if image.exists() and not _disk_info("isencrypted", image).get("encrypted"):
            raise StorageError("The selected workspace image is not encrypted.")
        password = _password(image, password_stdin, managed_account)
        if not image.exists():
            _create_image(image, private, password)
        with _mounted_workspace(image, mount, password) as workspace:
            del password
            yield workspace


def revoke_managed_workspace(encrypted_image, managed_account):
    """Detach any stale mount before destroying the managed workspace key."""
    if not managed_account or encrypted_image is None:
        raise StorageError(
            "A managed enrollment is required to revoke a workspace key."
        )
    with _locked_volume(encrypted_image) as (image, _, _):
        try:
            WorkspaceKeychain().delete(_keychain_account(image, managed_account))
        except (KeychainError, OSError) as exc:
            raise StorageError(str(exc)) from None
