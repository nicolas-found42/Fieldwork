import tempfile
import unittest
from pathlib import Path

from desk import Desk, put
from golden_eval import import_snapshot

TIME = "2026-12-05T14:00:00Z"
ATTENDEE = "nora@example.test"
TRANSCRIPT = (
    "Summary: An uncited generated summary.\n\n"
    "Nora Reed: I will send the depot map.\n"
    "Omar Vale: We could invite another carrier.\n"
    "Speaker: I will call the warehouse.\n"
)


def fixture(source, identity, title, body, **data):
    return {
        "source": source,
        "source_id": identity,
        "title": title,
        "body": body,
        "modified_at": TIME,
        **data,
    }


class MeetingsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.workspace = Path(directory.name)
        self.desk = Desk(self.workspace, mode="workspace")
        self.records = [
            fixture(
                "Google Calendar",
                "depot",
                "Depot planning",
                f"Starts: {TIME}\nEnds: 2026-12-05T14:30:00Z",
                participants=[{"name": "Nora Reed", "email": ATTENDEE}],
            ),
            fixture(
                "Google Calendar",
                "onboarding",
                "Onboarding review",
                "Starts: 2026-12-06T14:00:00Z",
            ),
            fixture("Meeting transcripts", "talk", "Depot planning", TRANSCRIPT),
            fixture(
                "Local folders",
                "pre-read",
                "Depot planning pre-read",
                "The group decided to use the east depot.\nCould we check the access hours?",
            ),
        ]
        self.load()

    def load(self, more=()):
        with self.desk.tx(write=True) as db:
            db.execute("delete from vault_sync")
        import_snapshot(
            self.desk,
            [*self.records, *more],
            "Fictional team",
            "Operator Lee",
            "operator@example.test",
        )
        self.ids = {
            item["source_id"]: item["id"]
            for item in self.desk.state()["records"]
            if item.get("authority") == "provider"
        }

    def save(self, event="depot", **updates):
        identity = self.ids[event]
        latest = self.desk.meeting_records(identity)
        self.desk.meeting_action(
            {
                "action": "save_meeting",
                "id": identity,
                "revision": latest["revision"],
                "data": {"notes": "Bring the depot checklist.", **updates},
            }
        )
        return self.desk.meeting_records(identity)

    def draft(self, action, event="depot", **extra):
        identity = self.ids[event]
        return self.desk.meeting_action(
            {
                "id": identity,
                "revision": self.desk.meeting_records(identity)["revision"],
                "action": action,
                **extra,
            }
        )["job"]

    def wait_for_review(self, identity):
        for _ in range(20):
            if not self.desk.tick():
                break
        return self.desk.inspect_job(identity)

    def test_independent_prep_sees_explicit_citations_with_no_transcript(self):
        data = self.save(event="onboarding", related=[self.ids["pre-read"]])
        self.assertIsNone(self.desk.state()["session"])
        self.assertEqual(data["notes"], "Bring the depot checklist.")
        self.assertIsNone(data["recap"])
        self.assertEqual(data["prep"]["decisions"][0]["source"], self.ids["pre-read"])
        self.assertIn("access hours", data["prep"]["questions"][0]["text"])
        self.assertEqual(data["event"]["starts"], "2026-12-06T14:00:00Z")
        with self.assertRaisesRegex(ValueError, "Link a transcript"):
            self.draft("draft_meeting_recap", event="onboarding")
        job = self.wait_for_review(self.draft("draft_meeting_prep", event="onboarding"))
        self.assertEqual(job["kind"], "brief")
        self.assertIn(self.ids["pre-read"], {item["id"] for item in job["pack"]})

    def test_unique_transcript_suggestion_and_ambiguous_selection(self):
        detail = self.desk.meeting_records(self.ids["depot"])
        self.assertEqual(detail["suggested_transcript"], self.ids["talk"])
        self.load(
            more=[
                fixture(
                    "Meeting transcripts",
                    "talk-two",
                    "Depot planning",
                    "Sam Starr: Bring another map.",
                ),
                fixture(
                    "Meeting transcripts",
                    "summary-only",
                    "Depot planning",
                    "Summary: Unattributed generated summary.",
                    transcript_available=False,
                ),
            ]
        )
        ambiguous = self.desk.meeting_records(self.ids["depot"])
        self.assertEqual(ambiguous["suggested_transcript"], "")
        self.assertEqual(
            {note["id"] for note in ambiguous["candidates"]},
            {self.ids["talk"], self.ids["talk-two"]},
        )
        with self.assertRaisesRegex(ValueError, "available meeting transcript"):
            self.save(transcript=self.ids["summary-only"])
        self.save(transcript=self.ids["talk"])
        self.assertEqual(
            self.desk.meeting_records(self.ids["depot"])["transcript"]["id"],
            self.ids["talk"],
        )

    def test_confirmed_tasks_and_gmail_draft_stay_in_shared_review(self):
        view = self.save(transcript=self.ids["talk"])
        [task] = view["recap"]["commitments"]
        self.assertEqual(
            (task["title"], task["owner"], task["due"]),
            ("Send the depot map", "Nora Reed", ""),
        )
        self.assertEqual(
            [line["text"] for line in view["recap"]["questions"]],
            ["We could invite another carrier.", "I will call the warehouse."],
        )
        self.desk.action("settings", {"send_on_approve": True, "confirmed": True})
        with self.assertRaisesRegex(ValueError, "scheduled attendee"):
            self.draft("draft_meeting_email", recipient="other@example.test")
        email = self.wait_for_review(
            self.draft("draft_meeting_email", recipient=ATTENDEE)
        )
        tasks = self.wait_for_review(self.draft("draft_meeting_tasks"))
        recap = self.wait_for_review(self.draft("draft_meeting_recap"))
        self.assertEqual(
            [job["stage"] for job in (email, tasks, recap)], ["ready", "ready", "ready"]
        )
        self.assertEqual(email["destination"], "Gmail drafts")
        self.assertEqual(email["output"]["to"], ATTENDEE)
        self.assertIn("send the depot map", email["body"])
        self.assertNotIn("call the warehouse", email["body"])
        self.assertIn("Owner: Nora Reed", tasks["body"])
        self.assertNotIn("call the warehouse", tasks["body"])
        self.assertNotIn("generated summary", recap["body"])
        revised = "\n\n".join(
            line
            for line in email["body"].split("\n\n")
            if "invite another carrier" not in line
        )
        self.desk.action(
            "edit", {"id": email["id"], "revision": email["revision"], "body": revised}
        )
        email = self.wait_for_review(email["id"])
        self.assertEqual((email["stage"], email["body"]), ("ready", revised))
        self.assertEqual(self.desk.state()["outbox"], [])
        self.desk.sync_requested.clear()
        with self.desk.tx(write=True) as db:
            put(db, "online", True)
        with self.assertRaisesRegex(ValueError, "Asana or Taming the Dragon"):
            self.desk.action(
                "approve",
                {
                    "id": tasks["id"],
                    "revision": tasks["revision"],
                    "delivery_provider": "hubspot",
                },
            )
        self.desk.action(
            "approve",
            {
                "id": tasks["id"],
                "revision": tasks["revision"],
                "delivery_provider": "asana",
            },
        )
        self.desk.action(
            "approve",
            {"id": email["id"], "revision": email["revision"], "acknowledged": True},
        )
        outbox = self.desk.state()["outbox"]
        self.assertEqual(
            {row["destination"] for row in outbox}, {"Asana tasks", "Gmail drafts"}
        )
        mail = next(row for row in outbox if row["destination"] == "Gmail drafts")
        self.assertEqual(mail["payload"]["operation"], "create_draft")

    def test_conflicting_committed_owners_and_dates_are_unresolved(self):
        self.load(
            more=[
                fixture(
                    "Meeting transcripts",
                    "conflict",
                    "Depot planning",
                    "Nora Reed: I will send the depot map by 2026-12-07.\n"
                    "Omar Vale: I will send the depot map by 2026-12-08.",
                ),
            ]
        )
        view = self.save(transcript=self.ids["conflict"])
        tasks = view["recap"]["commitments"]
        self.assertEqual([task["owner"] for task in tasks], ["Nora Reed", "Omar Vale"])
        self.assertTrue(
            all(task["owner_conflict"] and task["due_conflict"] for task in tasks)
        )
        with self.assertRaisesRegex(ValueError, "conflicting owners or due dates"):
            self.draft("draft_meeting_tasks")
