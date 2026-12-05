import tempfile
import unittest
from pathlib import Path

from desk import Desk


class DecisionsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        self.notes = self.root / "notes"
        self.notes.mkdir()
        self.approval = "Proceed with the order after Finance signs off."
        self.condition = "Finance sign-off is required before placing the order."
        self.note("Approval", self.approval)
        self.note("Condition", self.condition)
        self.desk = Desk(self.workspace, mode="workspace")
        self.desk.action(
            "configure_connection",
            {"source": "Local folders", "options": {"paths": [str(self.notes)]}},
        )
        self.desk.sync_workspace(False)
        self.sources = {
            row["title"]: row["id"]
            for row in self.desk.state()["records"]
            if row["source"] == "Local folders"
        }

    def note(self, title, body):
        (self.notes / f"{title}.md").write_text(
            f"# {title}\n\n{body}\n", encoding="utf-8"
        )

    def save(self, data, identity=None, revision=None):
        return self.desk.decision_action(
            {
                "action": "save_decision",
                "data": data,
                "id": identity or "",
                "revision": revision,
            }
        )["id"]

    def record(self, identity):
        return self.desk.decision_records(identity)["versions"]

    def approved_data(self):
        return {
            "title": "Purchase approval",
            "status": "recorded",
            "outcome": self.approval,
            "condition": self.condition,
            "evidence": {
                "approval": self.sources["Approval"],
                "condition": self.sources["Condition"],
            },
        }

    def test_pending_until_cited_and_conditional_approval_keeps_both_sources(self):
        self.assertEqual(self.desk.state()["accounts"], {})
        identity = self.save({"title": "Purchase approval", "outcome": self.approval})
        [pending] = self.record(identity)
        self.assertEqual(pending["status"], "pending")
        self.assertEqual(pending["owner"], "")
        with self.assertRaisesRegex(ValueError, "cite the approval"):
            self.save({**self.approved_data(), "evidence": {}}, identity, 1)
        with self.assertRaisesRegex(ValueError, "Cite the prerequisite"):
            self.save(
                {
                    **self.approved_data(),
                    "evidence": {"approval": self.sources["Approval"]},
                },
                identity,
                1,
            )
        self.save(self.approved_data(), identity, 1)
        recorded, prior = self.record(identity)
        self.assertEqual((recorded["status"], prior["status"]), ("recorded", "pending"))
        self.assertEqual(
            recorded["evidence"]["condition"]["id"], self.sources["Condition"]
        )
        self.assertEqual(
            recorded["evidence"]["approval"]["id"], self.sources["Approval"]
        )
        self.assertIn(self.condition, recorded["evidence"]["condition"]["body"])
        self.assertTrue(recorded["evidence"]["approval"]["observed"])
        self.assertEqual(self.desk.state()["outbox"], [])

    def test_revisions_keep_original_evidence_and_require_the_current_revision(self):
        data = self.approved_data()
        identity = self.save(data)
        self.note("Condition", "Legal review is also required.")
        self.desk.request_sync()
        self.desk.sync_workspace(False)
        [version] = self.record(identity)
        self.assertEqual(version["evidence"]["condition"]["availability"], "updated")
        self.assertIn(self.condition, version["evidence"]["condition"]["body"])
        self.save({**data, "rationale": "Review the replacement quote."}, identity, 1)
        current, prior = self.record(identity)
        self.assertEqual(
            current["evidence"]["condition"]["body"],
            prior["evidence"]["condition"]["body"],
        )
        with self.assertRaisesRegex(ValueError, "record changed"):
            self.save(data, identity, 1)
        self.save(
            {**data, "condition": "Legal review is also required.", "refresh": True},
            identity,
            2,
        )
        self.desk = Desk(self.workspace, mode="workspace")
        found = self.desk.decision_records(query="purchase")["records"]
        self.assertEqual([item["id"] for item in found], [identity])
        current, intermediate, prior = self.record(identity)
        self.assertEqual(
            [current["revision"], intermediate["revision"], prior["revision"]],
            [3, 2, 1],
        )
        self.assertIn("Legal review", current["evidence"]["condition"]["body"])
        self.assertIn(self.condition, prior["evidence"]["condition"]["body"])
        (self.notes / "Condition.md").unlink()
        self.desk.sync_workspace(False)
        self.assertEqual(
            self.record(identity)[0]["evidence"]["condition"]["availability"],
            "unavailable",
        )
        self.assertNotIn("body", self.record(identity)[0]["evidence"]["condition"])

    def test_explicit_brief_enters_existing_review_queue_once(self):
        identity = self.save(self.approved_data())
        request = {"action": "draft_decision", "id": identity, "revision": 1}
        job_id = self.desk.decision_action(request)["job"]
        self.assertEqual(self.desk.decision_action(request)["job"], job_id)
        self.assertTrue(self.desk.tick())
        [job] = self.desk.state()["jobs"]
        self.assertEqual(job["id"], job_id)
        self.assertEqual(job["kind"], "brief")
        self.assertEqual(job["stage"], "ready")
        self.assertIn(self.condition, job["body"])
        self.assertIn(f"[[{self.sources['Condition']}]]", job["body"])
        self.assertEqual(self.desk.state()["outbox"], [])
        with self.assertRaises(ValueError):
            self.desk.action("approve", {"id": job_id, "revision": job["revision"]})
        self.note(
            "Unrelated", "This unrelated source may not enter the decision brief."
        )
        self.desk.request_sync()
        self.desk.sync_workspace(False)
        self.desk.action(
            "regenerate",
            {"id": job_id, "revision": job["revision"], "revision_mode": "concise"},
        )
        for _ in range(10):
            if not self.desk.tick():
                break
        regenerated = self.desk.inspect_job(job_id)
        self.assertEqual(job["title"], regenerated["title"])
        self.assertEqual(
            {note["id"] for note in regenerated["pack"]}, set(self.sources.values())
        )
        self.assertNotIn("unrelated source", regenerated["body"])
