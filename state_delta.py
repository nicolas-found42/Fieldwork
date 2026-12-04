"""Change stamps for the desktop poll without retaining vault contents."""

import hashlib
import os
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path
from threading import Lock
from time import monotonic

from vault import FOLDERS

FILE_CHECK_INTERVAL = 1.0
FULL_REFRESH_INTERVAL = 45.0


def file_stamp(path):
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def markdown_stamp(root):
    """Inspect the same Markdown trees the vault reads without opening the notes."""
    result = hashlib.blake2b(digest_size=16)
    pending = [root / folder for folder in FOLDERS if folder != "_system"]
    while pending:
        directory = pending.pop()
        try:
            with os.scandir(directory) as entries:
                children = sorted(entries, key=lambda entry: entry.name)
        except FileNotFoundError:
            continue
        for entry in children:
            if entry.is_dir(follow_symlinks=False):
                pending.append(Path(entry.path))
            elif entry.name.endswith(".md"):
                path = Path(entry.path)
                if entry.is_symlink():
                    path = path.resolve()
                    if not path.is_relative_to(root):
                        continue
                result.update(os.fsencode(entry.path))
                result.update(repr(file_stamp(path)).encode())
    return result.digest()


class WorkspaceRevision:
    def __init__(self, desk, *, clock=monotonic):
        self.desk = desk
        self.clock = clock
        self.root = desk.vault.root.resolve()
        self._file_revision = None
        self._scan_at = float("-inf")
        self._lock = Lock()
        self._nonce = secrets.token_bytes(16)
        self._reader = sqlite3.connect(
            f"{desk.path.resolve().as_uri()}?mode=ro",
            uri=True,
            check_same_thread=False,
            timeout=0.1,
        )

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def close(self):
        with self._lock:
            self._reader.close()

    def current(self, *, voice_available=False, compact=False):
        """Return an opaque weak validator, or require a full read on failure."""
        with self._lock:
            try:
                now = self.clock()
                if now - self._scan_at >= FILE_CHECK_INTERVAL:
                    self._file_revision = markdown_stamp(self.root)
                    self._scan_at = now
                with closing(self._reader.execute("pragma data_version")) as cursor:
                    version = cursor.fetchone()[0]
                config = self.desk.connections
                state = (
                    version,
                    self.desk.network_available,
                    self.desk.syncing,
                    self.desk.sync_requested.is_set(),
                    self.desk.sync_generation,
                    self.desk.sync_progress,
                    file_stamp(config.path) if config else None,
                    voice_available,
                    compact,
                    # Some visible state, such as retention expiry, depends on time.
                    int(now // FULL_REFRESH_INTERVAL),
                )
            except (OSError, RuntimeError, sqlite3.Error):
                return None
            digest = hashlib.blake2b(self._nonce, digest_size=16)
            digest.update(self._file_revision)
            digest.update(repr(state).encode())
            return f'W/"{digest.hexdigest()}"'
