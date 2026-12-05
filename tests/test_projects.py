import tempfile
import unittest
from pathlib import Path

from desk import Desk, put
from golden_eval import Snapshot
from vault import Vault

TIME = "2026-12-05T14:00:00Z"
MEMBERSHIP = [{"id": "52", "name": "Depot relaunch"}]


def record(identity, title, body, source="Asana", **fields):
    return {
        "source_id": identity,
        "title": title,
        "body": body,
        "source": source,
        "folder": "docs",
        "modified_at": TIME,
        **fields,
    }


def sources():
    return {
        "Asana": [
            record(
                "launch",
                "Depot launch",
                "Status: Open\nDue: 2026-12-11",
                asana_projects=MEMBERSHIP,
                asana_milestone=True,
                asana_dependencies=["integration", "external"],
                participants=[{"name": "Nora Reed"}],
            ),
            record(
                "integration",
                "Finish the carrier integration",
                "Status: Open",
                asana_projects=MEMBERSHIP,
            ),
        ],
        "Slack": [
            record(
                "reason",
                "Release thread",
                "Depot launch is blocked until the carrier key arrives.",
                "Slack",
            ),
        ],
        "Local folders": [
            record(
                "plan",
                "Release plan",
                "## Dates\n\n- Milestone: Depot launch | Due: 2026-12-15",
                "Local folders",
            ),
        ],
        "Taming the Dragon": [
            record(
                "projects/4", "Warehouse update", "Status: Open", "Taming the Dragon"
            ),
            record(
                "tasks/5",
                "Review dock hours",
                "Status: Waiting\nProject: Warehouse update",
                "Taming the Dragon",
            ),
        ],
    }


def load(desk, groups):
    desk.vault = Vault(
        desk.vault.root,
        adapters=[Snapshot(provider, rows) for provider, rows in groups.items()],
        include_fixtures=False,
    )
    with desk.tx(write=True) as db:
        db.execute("delete from vault_sync")
        desk.vault.sync(db, {}, online=True)


class ProjectTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.desk = Desk(self.root, mode="workspace")
        self.groups = sources()
        self.load()
        self.project = "asana-52"

    def load(self):
        load(self.desk, self.groups)
        self.ids = {
            row["source_id"]: row["id"]
            for row in self.desk.state()["records"]
            if row.get("authority") == "provider"
        }

    def detail(self):
        return self.desk.project_records(self.project)

    def save(self):
        return self.desk.project_action(
            {
                "action": "save_project",
                "id": self.project,
                "revision": self.detail()["revision"],
                "data": {
                    "related": [self.ids["reason"], self.ids["plan"]],
                    "notes": "Ask for the key.",
                },
            }
        )

    def draft(self):
        return self.desk.project_action(
            {
                "action": "draft_project_update",
                "id": self.project,
                "revision": self.detail()["revision"],
            }
        )["job"]

    def review(self, job_id):
        for _ in range(20):
            if not self.desk.tick():
                break
        return self.desk.inspect_job(job_id)

    def test_workspace_preserves_conflicting_dates_and_blocker_evidence(self):
        self.assertEqual(self.desk.state()["accounts"], {})
        self.assertEqual(
            {item["title"] for item in self.desk.project_records()["records"]},
            {"Depot relaunch", "Warehouse update"},
        )
        dragon = self.desk.project_records(self.ids["projects/4"])
        self.assertEqual(
            [task["title"] for task in dragon["tasks"]], ["Review dock hours"]
        )
        self.save()
        data = self.detail()
        self.assertFalse(data["online"])
        self.assertEqual(data["notes"], "Ask for the key.")
        launch, integration = data["tasks"]
        self.assertEqual(
            (launch["title"], launch["status"], launch["owner"]),
            ("Depot launch", "Blocked", "Nora Reed"),
        )
        self.assertEqual(integration["owner"], "")
        self.assertEqual(launch["dependencies"][0]["id"], self.ids["integration"])
        self.assertEqual(launch["missing_dependencies"], ["external"])
        self.assertEqual(launch["explanations"][0]["id"], self.ids["reason"])
        self.assertTrue(launch["explanations"][0]["observed"])
        [milestone] = data["milestones"]
        self.assertTrue(milestone["conflict"])
        self.assertEqual(
            [(row["entry_date"], row["id"]) for row in milestone["sources"]],
            [("2026-12-11", self.ids["launch"]), ("2026-12-15", self.ids["plan"])],
        )
        self.assertIsNone(data["baseline_at"])

    def test_weekly_update_is_editable_with_a_saved_comparison_and_approval(self):
        self.save()
        job_id = self.draft()
        self.assertEqual(self.draft(), job_id)
        job = self.review(job_id)
        self.assertEqual(job["stage"], "ready", job.get("warnings"))
        self.assertEqual(
            {row["id"] for row in job["pack"]},
            {self.ids[key] for key in ("plan", "launch", "reason", "integration")},
        )
        self.assertIn("2026-12-11", job["body"])
        self.assertIn("2026-12-15", job["body"])
        self.assertIn(
            "Depot launch is blocked until the carrier key arrives", job["body"]
        )
        edited = "\n\n".join(
            line
            for line in job["body"].split("\n\n")
            if "recorded owner for" not in line
        )
        self.desk.action(
            "edit", {"id": job_id, "revision": job["revision"], "body": edited}
        )
        job = self.review(job_id)
        self.assertEqual(job["body"], edited)
        self.assertEqual(job["stage"], "ready", job.get("warnings"))
        self.desk.sync_requested.clear()
        with self.assertRaisesRegex(ValueError, "Reconnect"):
            self.desk.action(
                "approve",
                {"id": job_id, "revision": job["revision"], "acknowledged": True},
            )
        self.assertEqual(self.desk.state()["outbox"], [])
        self.assertTrue(self.detail()["baseline_at"])
        self.assertEqual(self.detail()["changes"], [])
        self.groups["Asana"][1]["body"] = "Status: Complete"
        self.load()
        self.assertEqual(
            {row["title"] for row in self.detail()["changes"]},
            {"Depot launch", "Finish the carrier integration"},
        )
        second = self.draft()
        self.assertNotEqual(job_id, second)
        self.assertEqual(
            {row["id"] for row in self.detail()["drafts"]}, {job_id, second}
        )
        self.assertEqual(len(self.detail()["last_draft"]["changes"]), 2)
        with self.desk.tx(write=True) as db:
            put(db, "online", True)
        self.desk.sync_requested.clear()
        with self.assertRaisesRegex(ValueError, "Reconnect"):
            self.desk.action(
                "approve",
                {"id": job_id, "revision": job["revision"], "acknowledged": True},
            )

    def test_unavailable_and_changed_sources_do_not_support_a_new_update(self):
        self.save()
        self.groups["Slack"][0]["body"] = "The carrier key has now arrived."
        self.load()
        self.assertEqual(self.detail()["related"][0]["availability"], "updated")
        self.assertFalse("explanations" in self.detail()["tasks"][0])
        with self.assertRaisesRegex(ValueError, "recapture"):
            self.draft()
        with self.desk.tx(write=True) as db:
            self.desk.vault.configure_policy(
                db, ["Local folders", "Taming the Dragon"], 90
            )
        current = self.detail()
        self.assertFalse(current["available"])
        self.assertEqual(current["related"][0]["availability"], "unavailable")
        self.assertNotIn("title", current["related"][0])
        [saved] = self.desk.project_records(query="depot")["records"]
        self.assertFalse(saved["available"])
