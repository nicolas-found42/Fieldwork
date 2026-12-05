import tempfile
import unittest
from pathlib import Path

import journal
from cloud_google_sources import DRIVE_CONTENT_UNAVAILABLE
from desk import Desk
from golden_eval import Snapshot
from vault import Vault

DAY = "2026-12-05"
STAMP = DAY + "T15:00:00Z"


def records():
    def note(key, title, body, folder, **fields):
        return {
            "source_id": key,
            "title": title,
            "body": body,
            "folder": folder,
            "modified_at": STAMP,
            **fields,
        }

    return {
        "Google Calendar": [
            note(f"event-{number}", title, f"Starts: {DAY}T{hour}:00:00Z", "meetings")
            for number, title, hour in (
                (1, "Supply review", "15"),
                (2, "Unselected agenda workshop", "16"),
                (3, "Unselected coordination meeting", "17"),
            )
        ],
        "Asana": [
            note(
                "review",
                "Prepare the handoff check",
                "Status: Complete\nDue: 2026-12-05",
                "docs",
            )
        ],
        "Gmail": [
            note(
                "handoff",
                "A handoff exchange",
                "The handoff was difficult when the owner was unclear.",
                "email",
            )
        ],
        "Google Drive": [
            note(
                "limited",
                "Restricted plan",
                "Subject only\n" + DRIVE_CONTENT_UNAVAILABLE,
                "docs",
            )
        ],
    }


def load(desk, groups):
    desk.vault = Vault(
        desk.vault.root,
        adapters=[Snapshot(provider, notes) for provider, notes in groups.items()],
        include_fixtures=False,
    )
    with desk.tx(write=True) as db:
        db.execute("delete from vault_sync")
        desk.vault.sync(db, {}, online=True)
        return {
            row["source_id"]: row["id"]
            for row in desk.vault.evidence(db)
            if row.get("source_id")
        }


class JournalTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.desk = Desk(self.root, mode="workspace")
        self.groups = records()
        self.ids = load(self.desk, self.groups)
        self.fields = {
            "title": "A local reflection",
            "period": "day",
            "start": DAY,
            "zone": "America/New_York",
            "providers": list(self.groups),
            "prose": "I want to clarify ownership before the next handoff.",
            "included": [
                {"id": self.ids[key], "annotation": "Review this next time."}
                for key in ("review", "handoff")
            ],
        }
        self.id = self.desk.journal_action(
            {"action": "save_journal", "data": self.fields}
        )["id"]

    def current(self):
        return self.desk.journal_records(self.id)

    def act(self, action, **fields):
        return self.desk.journal_action(
            {
                "action": action,
                "id": self.id,
                "revision": self.current()["revision"],
                **fields,
            }
        )

    def shared(self):
        with self.desk.tx() as db:
            return journal.shared_records(db)

    def test_timeline_supports_scheduled_metadata_and_explicit_themes(self):
        self.assertFalse(self.desk.state()["online"])
        self.assertEqual(self.desk.state()["accounts"], {})
        current = self.current()
        candidates = current["candidate_evidence"]["timeline"]
        scheduled = [row for row in candidates if row["label"] == "Scheduled event"]
        self.assertEqual(len(scheduled), 3)
        self.assertTrue(
            all(row["time_basis"] == "Scheduled start" for row in scheduled)
        )
        self.assertIn("T10:00-05:00", scheduled[0]["timestamp"])
        self.assertEqual(
            {row["id"] for row in current["included"]},
            {self.ids["review"], self.ids["handoff"]},
        )
        metadata = next(row for row in candidates if row["id"] == self.ids["limited"])
        self.assertFalse(metadata["content_available"])
        self.assertEqual(metadata["excerpt"], "")
        [proposal] = self.act("suggest_journal_themes")["proposals"]
        self.assertEqual(proposal["label"], "Handoff friction")
        self.assertEqual(proposal["basis"], [self.ids["handoff"]])
        self.assertEqual(current["approved_themes"], [])
        self.act("approve_journal_theme", label=proposal["label"])
        self.assertEqual(
            self.current()["approved_themes"][0]["label"], "Handoff friction"
        )

    def test_refresh_and_review_are_local_and_keep_authored_prose(self):
        self.groups["Gmail"][0]["body"] = (
            "The handoff was difficult until we clarified ownership."
        )
        load(self.desk, self.groups)
        self.assertEqual(self.current()["included"][1]["availability"], "updated")
        self.act("refresh_journal")
        current = self.current()
        self.assertEqual(current["prose"], self.fields["prose"])
        self.assertIn("clarified ownership", current["included"][1]["excerpt"])
        self.act("review_journal", include_evidence=False)
        private = self.desk.journal_export(self.id, self.current()["revision"]).decode()
        self.assertIn(self.fields["prose"], private)
        self.assertNotIn("clarified ownership", private)
        self.act("review_journal", include_evidence=True)
        revision = self.current()["revision"]
        self.desk = Desk(self.root, mode="workspace")
        load(self.desk, self.groups)
        full = self.desk.journal_export(self.id, revision).decode()
        self.assertIn("clarified ownership", full)
        self.assertIn("Your annotation", full)
        self.assertNotIn("Unselected agenda workshop", full)
        self.assertNotIn("Unselected coordination meeting", full)
        self.assertEqual(self.desk.state()["outbox"], [])

    def test_sharing_is_revocable_and_new_prose_needs_its_own_permission(self):
        self.assertEqual(self.shared(), {})
        self.act("share_journal", allowed=True)
        [private] = self.shared().values()
        self.assertEqual(private["body"], self.fields["prose"])
        self.assertNotIn("The handoff was difficult", private["body"])
        self.assertFalse(
            any(
                self.fields["prose"] in row.get("body", "")
                for row in self.desk.state()["records"]
            )
        )
        self.act("share_journal", allowed=False)
        self.assertEqual(self.shared(), {})
        self.act("share_journal", allowed=True)
        self.act(
            "save_journal", data={**self.fields, "prose": "A newly private revision."}
        )
        self.assertEqual(self.shared(), {})
        with self.desk.tx(write=True) as db:
            self.desk.vault.configure_policy(db, ["Asana"], None)
        included = self.current()["included"]
        self.assertEqual(included[1]["availability"], "unavailable")
        self.assertNotIn("excerpt", included[1])

    def test_blank_or_weekly_entry_saves_without_imported_context(self):
        blank = self.desk.journal_action(
            {
                "action": "save_journal",
                "data": {
                    "title": "Quiet week",
                    "start": DAY,
                    "period": "week",
                    "zone": "UTC",
                    "prose": "",
                    "included": [],
                    "providers": [],
                },
            }
        )["id"]
        entry = self.desk.journal_records(blank)
        self.assertEqual(entry["candidate_evidence"]["timeline"], [])
        self.assertEqual(entry["prose"], "")
        self.assertFalse(entry["shared"])
