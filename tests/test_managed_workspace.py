import json
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from test_workspace_storage import isolated_keychain

from cloud_sources import CloudConnections
from managed_workspace import Management, enroll, open_managed_workspace, sign
from workspace_storage import StorageError, open_workspace


class ManagedWorkspaceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory(prefix="fieldwork-sign-test-")
        cls.addClassCleanup(cls.temp_dir.cleanup)
        cls.keys = Path(cls.temp_dir.name)
        cls.key = cls.keys / "admin.pem"
        cls.public = cls.keys / "admin-pub.pem"
        subprocess.run(
            ["/usr/bin/openssl", "genrsa", "-out", str(cls.key), "2048"],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            [
                "/usr/bin/openssl",
                "rsa",
                "-in",
                str(cls.key),
                "-pubout",
                "-out",
                str(cls.public),
            ],
            check=True,
            capture_output=True,
        )

    def setUp(self):
        self.profile = enroll(
            self.keys / uuid4().hex,
            "flight-test",
            "https://pilot.invalid/devices/flight-test.json",
            self.public,
        )
        self.approved = {
            "enabled_sources": ["Gmail", "Google Calendar"],
            "retention_days": 30,
        }

    def poll(self, profile, answer):
        profile.next_poll = 0
        with patch("managed_workspace.fetch_policy", return_value=answer):
            profile.poll()

    def test_applies_signed_policy_and_keeps_it_offline_and_against_replay(self):
        profile = Management.read(self.profile)
        self.assertEqual(profile.policy()["enabled_sources"], [])
        valid = sign("flight-test", 2, self.key, policy=self.approved)
        self.poll(profile, valid)
        self.assertEqual(profile.policy(), self.approved)
        self.assertEqual(profile.cache.read_bytes(), valid)
        self.poll(profile, sign("flight-test", 1, self.key, revoke=True))
        self.assertFalse(profile.revoked)
        self.poll(profile, sign("wrong-device", 3, self.key, revoke=True))
        self.assertFalse(profile.revoked)
        forged = json.loads(sign("flight-test", 3, self.key, policy=self.approved))
        forged["command"].update(action="revoke", policy=None)
        self.poll(profile, json.dumps(forged).encode())
        self.assertFalse(profile.revoked)
        cached = Management.read(self.profile)
        with patch(
            "managed_workspace.fetch_policy",
            side_effect=urllib.error.URLError("offline"),
        ):
            cached.poll()
        self.assertEqual(cached.policy(), self.approved)

    @unittest.skipUnless(sys.platform == "darwin", "Uses APFS and macOS Keychain")
    def test_encrypted_workspace_revocation_survives_restart_and_preserves_separate_data(
        self,
    ):
        with tempfile.TemporaryDirectory() as directory:
            key_path = Path(directory) / "test.keychain"
            real_image = self.profile.parent / (uuid4().hex + ".sparsebundle")
            revoked = sign("flight-test", 4, self.key, revoke=True)
            calls = []

            def observe(mount):
                self.assertTrue(mount.is_mount())
                self.assertEqual((mount / "wrapped.txt").read_text(), "pilot corpus")
                credentials = CloudConnections(mount)
                self.assertEqual(credentials.token("Slack"), "synthetic-managed-token")
                credentials.forget_credentials()
                with self.assertRaisesRegex(ValueError, "Connect this provider first"):
                    credentials.token("Slack")
                calls.append(mount)

            with (
                isolated_keychain(key_path) as keychain,
                patch("workspace_storage.WorkspaceKeychain", return_value=keychain),
                patch("managed_workspace.WorkspaceKeychain", return_value=keychain),
                patch("cloud_sources.WorkspaceKeychain", return_value=keychain),
                patch("managed_workspace._forget_credentials", side_effect=observe),
                patch(
                    "managed_workspace.fetch_policy",
                    return_value=sign(
                        "flight-test",
                        3,
                        self.key,
                        policy=self.approved,
                    ),
                ) as fetch,
                open_workspace(encrypted_image=real_image) as other,
            ):
                (other.path / "safe.txt").write_text("unmanaged work")
                separate = CloudConnections(other.path)
                separate.configure("Slack", {"token": "synthetic-unmanaged-token"})
                with open_managed_workspace(self.profile) as device:
                    self.assertTrue(device.description["encrypted"])
                    self.assertEqual(device.policy(), self.approved)
                    self.assertFalse(device.should_close())
                    (device.path / "wrapped.txt").write_text("pilot corpus")
                    CloudConnections(device.path).configure(
                        "Slack", {"token": "synthetic-managed-token"}
                    )
                    image = device.management.image
                    mount = device.path
                    device.management.next_poll = 0
                    fetch.return_value = revoked
                    self.assertTrue(device.should_close())
                    self.assertTrue(mount.is_mount())
                self.assertEqual(calls, [mount])
                self.assertFalse(mount.is_mount())
                self.assertEqual(
                    (other.path / "safe.txt").read_text(), "unmanaged work"
                )
                self.assertEqual(separate.token("Slack"), "synthetic-unmanaged-token")
                self.assertTrue(image.is_dir())
                fetch.return_value = None
                with (
                    self.assertRaisesRegex(StorageError, "revoked"),
                    open_managed_workspace(self.profile),
                ):
                    self.fail("The revoked workspace reopened.")
                with (
                    self.assertRaisesRegex(StorageError, "missing from Keychain"),
                    open_workspace(encrypted_image=image),
                ):
                    self.fail("An unmanaged session opened a revoked workspace.")
                self.assertEqual(calls, [mount])
