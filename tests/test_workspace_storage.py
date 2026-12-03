import ctypes
import io
import os
import secrets
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from workspace_keychain import WorkspaceKeychain
from workspace_storage import StorageError, _disk_info, open_workspace


@contextmanager
def isolated_keychain(path):
    security = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
    core = ctypes.CDLL(
        "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
    )
    handle = ctypes.c_void_p
    keychain = handle()
    password = secrets.token_urlsafe(32).encode()
    create = security.SecKeychainCreate
    create.argtypes = [
        ctypes.c_char_p,
        ctypes.c_uint32,
        ctypes.c_char_p,
        ctypes.c_ubyte,
        handle,
        ctypes.POINTER(handle),
    ]
    create.restype = ctypes.c_int32
    status = create(
        os.fsencode(path), len(password), password, False, None, ctypes.byref(keychain)
    )
    if status:
        raise RuntimeError(f"Could not create isolated test Keychain ({status}).")
    security.SecKeychainDelete.argtypes = [handle]
    security.SecKeychainDelete.restype = ctypes.c_int32
    core.CFRelease.argtypes = [handle]
    core.CFRelease.restype = None
    try:
        yield WorkspaceKeychain(keychain)
    finally:
        security.SecKeychainDelete(keychain)
        core.CFRelease(keychain)


class WorkspaceStorageTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "Uses macOS Keychain")
    def test_keychain_updates_and_revokes_only_the_selected_account(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            isolated_keychain(Path(directory) / "test.keychain") as keychain,
        ):
            keychain.add(b"profile-a", b"first-key")
            keychain.set(b"profile-a", b"new-key")
            keychain.set(b"profile-b", b"separate-key")
            self.assertEqual(keychain.get(b"profile-a"), b"new-key")
            keychain.delete(b"profile-a")
            keychain.delete(b"profile-a")
            self.assertIsNone(keychain.get(b"profile-a"))
            self.assertEqual(keychain.get(b"profile-b"), b"separate-key")

    def test_plaintext_requires_explicit_selection_and_preserves_notes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "Legacy workspace"
            root.mkdir()
            old_note = root / "notes.md"
            old_note.write_text("User's unchanged note")
            with open_workspace(plaintext_path=root) as workspace:
                self.assertEqual(workspace.path, root.resolve())
                self.assertFalse(workspace.description["encrypted"])
            self.assertEqual(old_note.read_text(), "User's unchanged note")

            with (
                self.assertRaisesRegex(StorageError, "either a plaintext folder"),
                open_workspace(
                    plaintext_path=root, encrypted_image=root / "new.sparsebundle"
                ),
            ):
                self.fail("Plaintext and encrypted modes are mutually exclusive")

    @unittest.skipUnless(sys.platform == "darwin", "Uses APFS and macOS Keychain")
    def test_encrypted_workspace_keeps_markdown_editable_and_survives_reopen(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            image = root / "Encrypted workspace.sparsebundle"
            marker = f"Fictional session marker {secrets.token_hex(16)}"

            with (
                isolated_keychain(root / "test.keychain") as keychain,
                patch("workspace_storage.WorkspaceKeychain", return_value=keychain),
            ):
                with open_workspace(encrypted_image=image) as workspace:
                    mount = workspace.path
                    self.assertTrue(mount.is_mount())
                    self.assertTrue(workspace.description["encrypted"])
                    self.assertEqual(mount.parent.stat().st_mode & 0o777, 0o700)
                    (mount / "vault").mkdir()
                    (mount / "vault" / "session.md").write_text(marker)
                    with closing(sqlite3.connect(mount / "desk.sqlite3")) as db, db:
                        db.execute("CREATE TABLE sessions (body TEXT)")
                        db.execute("INSERT INTO sessions VALUES (?)", (marker,))

                    with (
                        self.assertRaisesRegex(
                            StorageError, "open in another Fieldwork process"
                        ),
                        open_workspace(encrypted_image=image),
                    ):
                        self.fail("A second server opened the same encrypted workspace")

                self.assertFalse(mount.is_mount())
                self.assertFalse((mount / "vault" / "session.md").exists())
                self.assertTrue(_disk_info("isencrypted", image)["encrypted"])
                self.assertTrue(any((image / "bands").iterdir()))
                for band in (image / "bands").iterdir():
                    self.assertNotIn(marker.encode(), band.read_bytes())

                incorrect = io.TextIOWrapper(io.BytesIO(b"incorrect-passphrase\n"))
                with (
                    patch("sys.stdin", incorrect),
                    self.assertRaisesRegex(StorageError, "could not be unlocked"),
                    open_workspace(encrypted_image=image, password_stdin=True),
                ):
                    self.fail("Opened a sealed image with an incorrect passphrase")

                with open_workspace(encrypted_image=image) as workspace:
                    self.assertEqual(workspace.path, mount)
                    self.assertEqual(
                        (mount / "vault" / "session.md").read_text(), marker
                    )
                    with closing(sqlite3.connect(mount / "desk.sqlite3")) as db:
                        self.assertEqual(
                            db.execute("SELECT body FROM sessions").fetchone(),
                            (marker,),
                        )

                    # An externally replaced index must not redirect app writes off-volume.
                    outside = root / "personal.sqlite3"
                    outside.write_text("Synthetic outside control")
                    index = mount / "desk.sqlite3"
                    index.unlink()
                    index.symlink_to(outside)

                with (
                    self.assertRaisesRegex(
                        StorageError, "regular file inside the encrypted image"
                    ),
                    open_workspace(encrypted_image=image),
                ):
                    self.fail("Opened an encrypted workspace with an off-volume index")
                self.assertFalse(mount.is_mount())
                self.assertEqual(outside.read_text(), "Synthetic outside control")


if __name__ == "__main__":
    unittest.main()
