import tempfile
import unittest
from pathlib import Path

from cloud_google_sources import DRIVE_CONTENT_UNAVAILABLE
from desk import Desk, put
from golden_eval import import_snapshot

QUESTION = "How do we onboard a contractor?"
POLICY = "Contractors must submit the background check form before onboarding."
EXCEPTION = "The contractor onboarding exception allows seasonal staff to submit the alternate checklist after approval."
CONFLICT = "Contractors must not submit the background check form during onboarding."


def fixture(identity, source, title, body, stamp=""):
    return {
        "source_id": identity,
        "source": source,
        "title": title,
        "body": body,
        "modified_at": stamp,
    }


class KnowledgeTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.workspace = Path(directory.name)
        self.desk = Desk(self.workspace, mode="workspace")
        self.fixtures = [
            fixture(
                "policy",
                "Google Drive",
                "Contractor onboarding policy",
                POLICY,
                "2026-11-14T12:00:00Z",
            ),
            fixture(
                "exception",
                "Slack",
                "Contractor onboarding exception",
                EXCEPTION,
                "2026-12-01T14:00:00Z",
            ),
            fixture(
                "conflict",
                "Gmail",
                "Contractor onboarding reply",
                CONFLICT,
                "2026-12-05T15:00:00Z",
            ),
            fixture(
                "metadata",
                "Google Drive",
                "Contractor onboarding appendix",
                DRIVE_CONTENT_UNAVAILABLE,
            ),
            fixture(
                "terminal",
                "Slack",
                "Test terminal access",
                "To provision a test terminal, open the sandbox console and select Reset.\n"
                "The tote inventory is ready.",
            ),
        ]
        self.load(self.fixtures)

    def load(self, fixtures):
        with self.desk.tx(write=True) as db:
            db.execute("delete from vault_sync")
        import_snapshot(
            self.desk,
            fixtures,
            "Fictional team",
            "Operator Lee",
            "operator@example.test",
        )
        self.ids = {
            row["source_id"]: row["id"]
            for row in self.desk.state()["records"]
            if row.get("authority") == "provider"
        }

    def ask(self, question=QUESTION, **options):
        result = self.desk.knowledge_action(
            {"action": "ask_knowledge", "question": question, **options}
        )
        return self.desk.knowledge_records(result["id"])

    def test_policy_designation_preserves_exception_and_factual_conflict(self):
        answer = self.ask()
        self.assertIsNone(self.desk.state()["session"])
        self.assertFalse(any(row["governing"] for row in answer["clauses"]))
        self.desk.knowledge_action(
            {
                "action": "designate_knowledge_policy",
                "id": answer["id"],
                "revision": 1,
                "governing": [self.ids["policy"]],
            }
        )
        answer = self.desk.knowledge_records(answer["id"])
        governing = next(row for row in answer["sources"] if row.get("governing"))
        self.assertEqual(governing["modified"], "2026-11-14T12:00:00Z")
        self.assertEqual(answer["clauses"][0]["text"], POLICY)
        exceptions = [row for row in answer["clauses"] if row["exception"]]
        self.assertIn(
            (self.ids["exception"], EXCEPTION),
            [(row["source"], row["text"]) for row in exceptions],
        )
        self.assertTrue(
            any(
                {pair["first"]["text"], pair["second"]["text"]} == {POLICY, CONFLICT}
                for pair in answer["conflicts"]
            )
        )
        missing = next(
            row for row in answer["sources"] if row["id"] == self.ids["metadata"]
        )
        self.assertFalse(missing["content_available"])
        self.assertEqual(missing["passages"], [])
        self.assertFalse(answer["can_draft"])

    def test_no_answer_and_explicit_provider_scope(self):
        gap = self.ask("How long is the flight reimbursement window?")
        self.assertEqual(gap["clauses"], [])
        self.assertIn(
            "The available passages do not settle this question.", gap["gaps"]
        )
        scoped = self.ask(providers=["Google Drive"])
        self.assertTrue(scoped["sources"])
        self.assertEqual({row["source"] for row in scoped["sources"]}, {"Google Drive"})
        self.assertFalse(scoped["conflicts"])

    def test_conversation_guidance_creates_an_editable_scoped_handbook_draft(self):
        answer = self.ask("How do we provision a test terminal?", providers=["Slack"])
        self.assertTrue(answer["can_draft"])
        self.assertIsNone(answer["sources"][0]["modified"])
        request = {"action": "draft_handbook", "id": answer["id"], "revision": 1}
        identity = self.desk.knowledge_action(request)["job"]
        self.assertEqual(self.desk.knowledge_action(request)["job"], identity)
        self.assertTrue(self.desk.tick())
        job = self.desk.inspect_job(identity)
        self.assertEqual(job["stage"], "ready")
        self.assertIn("open the sandbox console", job["body"])
        self.assertNotIn("tote inventory", job["body"])
        self.assertEqual(
            {row["destination"] for row in job["output"]["delivery_options"]},
            {"Drive documents", "Notion"},
        )
        self.assertEqual(self.desk.state()["outbox"], [])
        self.desk.sync_requested.clear()
        with self.desk.tx(write=True) as db:
            put(db, "online", True)
        self.desk.action(
            "approve",
            {
                "id": identity,
                "revision": job["revision"],
                "acknowledged": True,
                "delivery_provider": "notion",
            },
        )
        self.assertEqual(
            [row["destination"] for row in self.desk.state()["outbox"]], ["Notion"]
        )

    def test_refreshed_policy_requires_review_and_missing_citations_are_disclosed(self):
        answer = self.ask()
        old = self.ids["policy"]
        self.desk.knowledge_action(
            {
                "action": "designate_knowledge_policy",
                "id": answer["id"],
                "revision": 1,
                "governing": [old],
            }
        )
        updated = [
            {**row, "body": "Contractors must submit the owner form before onboarding."}
            if row["source_id"] == "policy"
            else row
            for row in self.fixtures
        ]
        self.load(updated)
        stale = self.desk.knowledge_records(answer["id"])
        self.assertEqual(
            next(row for row in stale["sources"] if row["id"] == old)["availability"],
            "updated",
        )
        with self.assertRaisesRegex(ValueError, "Refresh the answer"):
            self.desk.knowledge_action(
                {
                    "action": "designate_knowledge_policy",
                    "id": answer["id"],
                    "revision": 2,
                    "governing": [old],
                }
            )
        refreshed = self.ask(id=answer["id"], revision=2)
        self.assertFalse(refreshed["governing"])
        with self.desk.tx(write=True) as db:
            path = db.execute("select path from records where id=?", (old,)).fetchone()[
                0
            ]
            self.desk.vault._remove_record(db, old, path)
        offline = self.desk.knowledge_records(answer["id"])
        record = next(row for row in offline["sources"] if row["id"] == old)
        self.assertEqual(record["availability"], "unavailable")
        self.assertEqual(record["passages"], [])
