"""Local management emulator for disposable Fieldwork replicas."""

import argparse
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from workspace_storage import StorageError, Workspace

_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_CONTROL = "fieldwork-device-lab.sqlite3"


def _stamp():
    return datetime.now(UTC).isoformat(timespec="seconds")


def _directory(path, *, private=False):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise StorageError(
            f"A managed directory was replaced or is not owned by this user: {path}"
        )
    if private and info.st_mode & 0o077:
        raise StorageError(f"A managed directory is accessible to other users: {path}")
    return info.st_dev, info.st_ino


def _linux_mounts(mountinfo):
    for line in mountinfo.splitlines():
        fields = line.split()
        if len(fields) < 5:
            raise StorageError("The system did not return a valid mount table.")
        mountpoint = re.sub(
            rb"\\([0-7]{3})", lambda match: bytes([int(match[1], 8)]), fields[4]
        )
        yield Path(os.fsdecode(mountpoint))


def _remove_replica(workspace, identity):
    try:
        found = _directory(workspace, private=True)
    except FileNotFoundError:
        return  # An interrupted reset already removed the replica.
    if found != identity:
        raise StorageError(
            "The disposable workspace was replaced. Reset stopped without touching it."
        )
    if not shutil.rmtree.avoids_symlink_attacks:
        raise StorageError("Safe replica removal is unavailable on this platform.")
    if sys.platform.startswith("linux"):
        # Bind mounts can report the same filesystem device as their parent.
        try:
            mounts = Path("/proc/self/mountinfo").read_bytes()
        except OSError:
            raise StorageError(
                "The system mount table is unavailable. Reset stopped."
            ) from None
        if not mounts or any(
            path.is_relative_to(workspace) for path in _linux_mounts(mounts)
        ):
            raise StorageError(
                "The disposable workspace contains an external mount. Reset stopped."
            )

    def walk_error(exc):
        raise exc

    # Refuse other mount points and non-workspace material before removing any file.
    for folder, directories, files in os.walk(
        workspace, followlinks=False, onerror=walk_error
    ):
        for name in directories + files:
            item = Path(folder) / name
            info = item.lstat()
            if info.st_dev != found[0] or not (
                stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)
            ):
                raise StorageError(
                    "The disposable workspace contains an external mount or special file. Reset stopped."
                )
    if _directory(workspace, private=True) != identity:
        raise StorageError(
            "The disposable workspace moved during reset. Reset stopped."
        )
    shutil.rmtree(workspace)


class Lab:
    def __init__(self, root):
        if os.name != "posix":
            raise StorageError("The disposable device lab requires macOS or Linux.")
        requested = Path(root).expanduser()
        if requested.is_symlink():
            raise StorageError("Use the actual device lab path.")
        self.root = requested.resolve()
        self.control = self.root / _CONTROL

    def initialize(self):
        try:
            self.root.mkdir(mode=0o700)
        except FileExistsError:
            raise StorageError(
                "Choose a new directory for the disposable device lab."
            ) from None
        (self.root / "replicas").mkdir(mode=0o700)
        with closing(sqlite3.connect(self.control)) as db, db:
            db.executescript("""
                CREATE TABLE lab(path TEXT NOT NULL, device INTEGER NOT NULL, inode INTEGER NOT NULL);
                CREATE TABLE devices(
                    name TEXT PRIMARY KEY,
                    folder_device INTEGER NOT NULL, folder_inode INTEGER NOT NULL,
                    workspace_device INTEGER NOT NULL, workspace_inode INTEGER NOT NULL,
                    online INTEGER NOT NULL DEFAULT 0, requested_at TEXT, revoked_at TEXT
                );
            """)
            db.execute(
                "INSERT INTO lab VALUES (?, ?, ?)",
                (str(self.root), *_directory(self.root, private=True)),
            )

    @contextmanager
    def transaction(self, *, write=False):
        identity = _directory(self.root, private=True)
        _directory(self.root / "replicas", private=True)
        for suffix in ("", "-journal", "-wal", "-shm"):
            path = self.control.with_name(_CONTROL + suffix)
            try:
                info = path.lstat()
            except FileNotFoundError:
                if not suffix:
                    raise StorageError(
                        "A valid Fieldwork device lab is required."
                    ) from None
                continue
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_nlink != 1
            ):
                raise StorageError("A valid Fieldwork device lab is required.")
        with (
            closing(
                sqlite3.connect(f"{self.control.as_uri()}?mode=rw", uri=True)
            ) as db,
            db,
        ):
            db.row_factory = sqlite3.Row
            if write:
                db.execute("BEGIN IMMEDIATE")
            proof = db.execute("SELECT path, device, inode FROM lab").fetchone()
            if proof is None or tuple(proof) != (str(self.root), *identity):
                raise StorageError("A valid Fieldwork device lab is required.")
            yield db

    def enroll(self, device):
        name = self._validate_name(device)
        with self.transaction(write=True) as db:
            if db.execute("SELECT 1 FROM devices WHERE name=?", (name,)).fetchone():
                raise StorageError(
                    "This device name is already enrolled. Choose a new name."
                )
            folder = self.root / "replicas" / name
            folder.mkdir(mode=0o700)
            workspace = folder / "workspace"
            workspace.mkdir(mode=0o700)
            db.execute(
                "INSERT INTO devices(name,folder_device,folder_inode,workspace_device,workspace_inode) VALUES (?,?,?,?,?)",
                (name, *_directory(folder), *_directory(workspace)),
            )

    @staticmethod
    def _validate_name(device):
        if not _NAME.fullmatch(device):
            raise StorageError(
                "Use a device name of up to 40 lowercase letters, digits, or hyphens."
            )
        return device

    def _device(self, db, name):
        row = db.execute(
            "SELECT * FROM devices WHERE name=?", (self._validate_name(name),)
        ).fetchone()
        if row is None:
            raise StorageError("This device is not enrolled in the disposable lab.")
        return row

    def status(self):
        with self.transaction() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT name, online, requested_at, revoked_at FROM devices ORDER BY name"
                )
            ]

    def stage_reset(self, name):
        with self.transaction(write=True) as db:
            row = self._device(db, name)
            if row["revoked_at"] or row["online"]:
                raise StorageError(
                    "A reset can be staged only for an offline, enrolled replica."
                )
            if row["requested_at"] is None:
                db.execute(
                    "UPDATE devices SET requested_at=? WHERE name=?", (_stamp(), name)
                )

    def set_connected(self, name, online):
        with self.transaction(write=True) as db:
            row = self._device(db, name)
            if row["revoked_at"]:
                return
            if not online and row["online"] and row["requested_at"]:
                raise StorageError(
                    "The reset was already delivered to this disposable replica."
                )
            db.execute("UPDATE devices SET online=? WHERE name=?", (int(online), name))
        if online and self.should_reset(name):
            with self._lease(name, allow_active=True) as (workspace, _):
                if workspace is not None:
                    self._reset_if_delivered(name, workspace)

    def should_reset(self, name):
        with self.transaction() as db:
            row = self._device(db, name)
            return bool(row["online"] and row["requested_at"] and not row["revoked_at"])

    @contextmanager
    def _lease(self, name, *, allow_active=False):
        import fcntl

        with self.transaction() as db:
            row = self._device(db, name)
        folder = self.root / "replicas" / name
        if _directory(folder, private=True) != (
            row["folder_device"],
            row["folder_inode"],
        ):
            raise StorageError("The enrolled replica directory was replaced.")
        fd = os.open(folder / ".lease", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "rb+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if not allow_active:
                    raise StorageError(
                        "This disposable replica is already open."
                    ) from None
                yield None, None
                return
            yield folder / "workspace", lock

    def _reset_if_delivered(self, name, workspace, *, closing_lease=None):
        with self.transaction(write=True) as db:
            try:
                row = self._device(db, name)
                if row["revoked_at"]:
                    return True
                if not row["online"] or not row["requested_at"]:
                    return False
                identity = row["workspace_device"], row["workspace_inode"]
                _remove_replica(workspace, identity)
                db.execute(
                    "UPDATE devices SET online=0, revoked_at=? WHERE name=?",
                    (_stamp(), name),
                )
                return True
            finally:
                # A reconnect cannot publish a reset between this final check and release.
                if closing_lease:
                    closing_lease.close()

    @contextmanager
    def open(self, name):
        with self._lease(name) as (workspace, lock):
            if self._reset_if_delivered(name, workspace):
                raise StorageError(
                    "This disposable replica was reset. Enroll a new device to continue."
                )
            with self.transaction() as db:
                row = self._device(db, name)
            if _directory(workspace, private=True) != (
                row["workspace_device"],
                row["workspace_inode"],
            ):
                raise StorageError("The enrolled workspace directory was replaced.")
            try:
                yield ManagedWorkspace(
                    workspace,
                    {
                        "kind": "managed-demo",
                        "label": "Disposable device replica",
                        "description": "This lab replica can be reset by the simulated management console.",
                        "encrypted": False,
                    },
                    self,
                    name,
                )
            finally:
                self._reset_if_delivered(name, workspace, closing_lease=lock)


@dataclass(frozen=True)
class ManagedWorkspace(Workspace):
    lab: Lab
    name: str

    def should_close(self):
        return self.lab.should_reset(self.name)


def open_device(root, name):
    return Lab(root).open(name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--lab", required=True, type=Path, help="Path to the disposable lab directory"
    )
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("init", help="Create a lab in a new directory")
    subcommands.add_parser("status", help="List enrolled devices and reset status")
    subcommands.add_parser(
        "enroll", help="Create an offline disposable replica"
    ).add_argument("device")
    subcommands.add_parser(
        "stage-reset", help="Queue a reset for an offline replica"
    ).add_argument("device")
    subcommands.add_parser(
        "reconnect", help="Deliver queued operations to a replica"
    ).add_argument("device")
    subcommands.add_parser(
        "disconnect", help="Simulate a replica losing connectivity"
    ).add_argument("device")
    args = parser.parse_args()
    try:
        lab = Lab(args.lab)
        if args.command == "init":
            lab.initialize()
        elif args.command == "enroll":
            lab.enroll(args.device)
        elif args.command == "stage-reset":
            lab.stage_reset(args.device)
        elif args.command in ("reconnect", "disconnect"):
            lab.set_connected(args.device, args.command == "reconnect")
        print(json.dumps(lab.status(), indent=2))
    except (StorageError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
