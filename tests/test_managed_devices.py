import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from managed_devices import Lab, open_device
from workspace_storage import StorageError


class ManagedDevicesTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="fieldwork-managed-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.lab = Lab(self.root / "disposable lab")
        self.lab.initialize()

    def test_reconnect_resets_only_the_selected_replica_after_it_closes(self):
        self.lab.enroll("flight-laptop")
        self.lab.enroll("desk-laptop")
        personal = self.root / "personal-notes.md"
        personal.write_text("A personal file outside the lab")

        with (
            open_device(self.lab.root, "desk-laptop") as desk,
            open_device(self.lab.root, "flight-laptop") as flight,
        ):
            preserved = desk.path / "notes.md"
            preserved.write_text("Preserved colleague notes")
            doomed = flight.path / "notes.md"
            doomed.write_text("Disposable test notes")

            self.lab.stage_reset("flight-laptop")
            self.assertFalse(flight.should_close())
            self.assertTrue(doomed.exists())
            self.lab.set_connected("flight-laptop", True)
            self.assertTrue(flight.should_close())
            self.assertTrue(doomed.exists())
            self.assertFalse(desk.should_close())

        self.assertFalse(doomed.exists())
        self.assertEqual(preserved.read_text(), "Preserved colleague notes")
        self.assertEqual(personal.read_text(), "A personal file outside the lab")
        status = {row["name"]: row for row in self.lab.status()}
        self.assertIsNotNone(status["flight-laptop"]["revoked_at"])
        self.assertIsNone(status["desk-laptop"]["revoked_at"])
        with (
            self.assertRaisesRegex(StorageError, "replica was reset"),
            open_device(self.lab.root, "flight-laptop"),
        ):
            self.fail("A revoked replica opened again")

    def test_reconnect_refuses_outward_symlinks_and_retries_when_removed(self):
        self.lab.enroll("demo")
        personal = self.root / "private"
        personal.mkdir()
        (personal / "note.md").write_text("A personal note")
        with open_device(self.lab.root, "demo") as device:
            pointer = device.path / "external"
            pointer.symlink_to(personal, target_is_directory=True)
            (device.path / "test.md").write_text("Disposable data")

        self.lab.stage_reset("demo")
        with self.assertRaisesRegex(StorageError, "special file"):
            self.lab.set_connected("demo", True)
        self.assertTrue((pointer.parent / "test.md").exists())
        self.assertEqual((personal / "note.md").read_text(), "A personal note")
        pointer.unlink()
        self.lab.set_connected("demo", True)
        self.assertFalse(pointer.parent.exists())

    def test_existing_personal_folder_and_unenrolled_paths_are_refused(self):
        with self.assertRaisesRegex(StorageError, "Choose a new directory"):
            Lab(self.root).initialize()
        with self.assertRaisesRegex(StorageError, "device name"):
            self.lab.enroll("../personal")
        with self.assertRaisesRegex(StorageError, "device is not enrolled"):
            self.lab.stage_reset("unknown")

    def test_reconnect_refuses_a_nested_same_device_mount(self):
        self.lab.enroll("mounted")
        with open_device(self.lab.root, "mounted") as replica:
            attached = replica.path / "connected folder"
            attached.mkdir()
            note = attached / "note.md"
            note.write_text("Synthetic mounted data")
        self.lab.stage_reset("mounted")
        mount_point = str(attached).replace(" ", r"\040")
        mountinfo = (
            f"332 45 8:1 /subtree {mount_point} rw - ext4 /dev/disk rw\n".encode()
        )
        with (
            patch("managed_devices.sys.platform", "linux"),
            patch("managed_devices.Path.read_bytes", return_value=mountinfo),
            self.assertRaisesRegex(StorageError, "contains an external mount"),
        ):
            self.lab.set_connected("mounted", True)
        self.assertEqual(note.read_text(), "Synthetic mounted data")

    def test_reconnect_refuses_to_erase_a_folder_swapped_into_the_replica_path(self):
        self.lab.enroll("flight")
        with open_device(self.lab.root, "flight") as replica:
            original = replica.path
            (original / "session.md").write_text("Disposable replica")
        self.lab.stage_reset("flight")

        replacement = self.root / "personally owned fixture"
        replacement.mkdir(mode=0o700)
        (replacement / "private.md").write_text("Synthetic personal note")
        moved = self.root / "original replica fixture"
        original.rename(moved)
        replacement.rename(original)

        with self.assertRaisesRegex(StorageError, "workspace was replaced"):
            self.lab.set_connected("flight", True)
        self.assertEqual(
            (original / "private.md").read_text(), "Synthetic personal note"
        )
        self.assertEqual((moved / "session.md").read_text(), "Disposable replica")
        self.assertIsNone(self.lab.status()[0]["revoked_at"])


if __name__ == "__main__":
    unittest.main()
