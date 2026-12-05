import tempfile
import unittest
from pathlib import Path

from test_journal import DAY, STAMP, load

from cloud_google_sources import DRIVE_CONTENT_UNAVAILABLE
from desk import Desk

QUERY = "Who worked on the legacy database import?"


def fixtures():
    def note(identity, title, body, **fields):
        return {
            "source_id": identity,
            "title": title,
            "body": body,
            "folder": "docs",
            "modified_at": STAMP,
            "url": "https://example.test/" + identity,
            **fields,
        }

    return {
        "Local folders": [
            note(
                "author",
                "Migration notes",
                "## Page 1 (text)\nAuthor: Alex Chen\nLegacy database import validation requires a schema mapping.",
            )
        ],
        "Asana": [
            note(
                "assignment",
                "Legacy database import rollout",
                "Status: Complete\nDue: 2026-12-05",
                participants=[{"name": "Alex Chen", "email": "alex@example.test"}],
            )
        ],
        "Google Drive": [
            note(
                "ownership",
                "Legacy database import plan",
                DRIVE_CONTENT_UNAVAILABLE,
                participants=[{"name": "Rowan Moss", "email": "rowan@example.test"}],
            )
        ],
        "Google Calendar": [
            note(
                "scheduled",
                "Legacy database import review",
                "Starts: 2026-12-05T14:00:00Z",
                participants=[{"name": "Nora Lake"}],
            )
        ],
        "Meeting transcripts": [
            note(
                "talk",
                "Database migration planning",
                "Summary: Legacy database import.\n\n"
                "Sam Li: I maintain the legacy database import validator.\n"
                "Speaker 1: The import file is ready.",
            )
        ],
        "Slack": [
            note(
                "discussion",
                "Database operations · Slack thread",
                "U1234ABCD (2026-12-05T15:00:00+00:00)\nThe legacy database import can reuse the mapper.",
            )
        ],
        "Gmail": [
            note(
                "email",
                "Legacy database import request",
                "From: Mira West <mira@example.test>\nTo: Irving Example <irving@example.test>\n\n"
                "The legacy database import plan is ready.",
            )
        ],
        "HubSpot": [
            note(
                "contacts/42",
                "Dana Import",
                "Name: Dana Import\nEmail: dana@example.test\nCompany: Fictional team\nRole: Data lead\nAmount: 19000",
            ),
            note(
                "deals/88",
                "Legacy database import opportunity",
                "Deal: Legacy import\nAmount: 42,000",
            ),
        ],
    }


class CollaboratorsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.desk = Desk(self.root, mode="workspace")
        self.groups = fixtures()
        load(self.desk, self.groups)

    def find(self, providers=None, query=QUERY, shared=()):
        return self.desk.collaborator_action(
            {
                "action": "find_collaborators",
                "data": {
                    "query": query,
                    "providers": providers
                    or [key for key in self.groups if key != "HubSpot"],
                    "shared": list(shared),
                },
            }
        )["contributions"]

    def save(self, title, rows=()):
        return self.desk.collaborator_action(
            {
                "action": "save_collaborator",
                "data": {
                    "title": title,
                    "notes": "Reviewed for this fictional workspace.",
                    "contributions": [row["id"] for row in rows],
                    "contexts": {
                        row["id"]: row["context"] for row in rows if row["context"]
                    },
                    "scope": {
                        "providers": sorted({row["source"] for row in rows}),
                        "shared": [
                            row["source_id"]
                            for row in rows
                            if row["source"] == "Shared journal"
                        ],
                    },
                },
            }
        )["id"]

    def act(self, identity, action, **fields):
        return self.desk.collaborator_action(
            {
                "action": action,
                "id": identity,
                "revision": self.desk.collaborator_records(identity)["revision"],
                "data": fields,
            }
        )

    def test_search_explains_roles_and_preserves_unresolved_identity(self):
        found = self.find()
        by_role = {row["relation"]: row for row in found}
        self.assertEqual(by_role["authored"]["name"], "Alex Chen")
        self.assertIn("schema mapping", by_role["authored"]["context"])
        self.assertEqual(by_role["authored"]["location"], "Page 1 (text) · line 2")
        self.assertEqual(by_role["assigned"]["name"], "Alex Chen")
        self.assertNotEqual(
            by_role["assigned"]["identity"], by_role["authored"]["identity"]
        )
        self.assertEqual(
            by_role["authored"]["identity_basis"], "Name-only source identity"
        )
        self.assertIn("Status: Complete", by_role["assigned"]["quote"])
        self.assertTrue(by_role["owned"]["metadata_only"])
        self.assertEqual(by_role["owned"]["quote"], "")
        self.assertEqual(by_role["scheduled"]["date_basis"], "Scheduled start")
        self.assertTrue(
            any(
                row["name"] == "Sam Li" and "maintain" in row["responsibility"]
                for row in found
            )
        )
        self.assertTrue(
            any(row["identity_basis"] == "Unresolved speaker identity" for row in found)
        )
        self.assertEqual(by_role["posted"]["identity_basis"], "Connector identifier")
        self.assertEqual(by_role["sent"]["name"], "Mira West")
        self.assertFalse(any(row["name"] == "Irving Example" for row in found))
        self.assertFalse(self.desk.state()["online"])
        self.assertIsNone(self.desk.state()["session"])

    def test_merging_and_splitting_keep_original_contributions_and_revisions(self):
        people = {
            row["relation"]: row
            for row in self.find(providers=["Local folders", "Asana"])
        }
        author = self.save("Alex Chen from the playbook", [people["authored"]])
        assignee = self.save("Alex Chen from the tracker", [people["assigned"]])
        with self.assertRaisesRegex(ValueError, "Confirm"):
            self.act(author, "merge_collaborators", source=assignee, revision=1)
        self.act(
            author, "merge_collaborators", source=assignee, revision=1, confirmed=True
        )
        merged = self.desk.collaborator_records(author)
        old = self.desk.collaborator_records(assignee)
        self.assertEqual(old["merged_into"], author)
        self.assertEqual(
            {row["id"] for row in merged["contributions"]},
            {row["id"] for row in people.values()},
        )
        target = self.act(
            author,
            "split_collaborator",
            title="Tracked Alex Chen",
            contributions=[people["assigned"]["id"]],
        )["split"]
        self.desk = Desk(self.root, mode="workspace")
        load(self.desk, self.groups)
        kept = self.desk.collaborator_records(author)
        split = self.desk.collaborator_records(target)
        self.assertEqual(kept["contributions"][0]["original_id"], "author")
        self.assertIn("schema mapping", kept["contributions"][0]["context"])
        self.assertEqual(split["contributions"][0]["original_id"], "assignment")
        self.assertEqual(split["contributions"][0]["id"], people["assigned"]["id"])
        self.assertEqual(split["related"], [author])
        self.assertEqual(
            len(self.desk.collaborator_records(author, revision=2)["contributions"]), 2
        )
        self.groups["Local folders"][0]["body"] = (
            "## Page 1 (text)\nAuthor: Alex Chen\nThe new playbook removes the old mapping."
        )
        load(self.desk, self.groups)
        contribution = self.desk.collaborator_records(author)["contributions"][0]
        self.assertEqual(contribution["availability"], "updated")
        self.act(
            author,
            "save_collaborator",
            title="Alex Chen’s source notes",
            notes="Reviewed identity.",
            contributions=[contribution["id"]],
            contexts={contribution["id"]: contribution["context"]},
            scope={"providers": ["Local folders"]},
        )
        self.assertIn(
            "schema mapping",
            self.desk.collaborator_records(author)["contributions"][0]["context"],
        )
        self.assertEqual(self.desk.state()["outbox"], [])

    def test_hubspot_topic_results_contain_contact_identity_fields_only(self):
        self.assertFalse(any(row["source"] == "HubSpot" for row in self.find()))
        [identity] = self.find(providers=["HubSpot"], query="Import")
        self.assertEqual(identity["relation"], "identity")
        self.assertEqual(identity["name"], "Dana Import")
        self.assertIn("Company: Fictional team", identity["quote"])
        self.assertNotIn("Amount", str(identity))
        self.assertNotIn("opportunity", str(identity))

    def test_private_reflections_require_scoped_grant_and_selection(self):
        entry = self.desk.journal_action(
            {
                "action": "save_journal",
                "data": {
                    "title": "Legacy import reflection",
                    "start": DAY,
                    "period": "day",
                    "zone": "UTC",
                    "prose": "Mentioned: Aster Finch",
                },
            }
        )["id"]
        key = "journal-" + entry

        def grant(scope, allowed):
            self.desk.journal_action(
                {
                    "action": "share_journal",
                    "id": entry,
                    "revision": self.desk.journal_records(entry)["revision"],
                    "scope": scope,
                    "allowed": allowed,
                }
            )

        grant("chat", True)
        self.assertEqual(self.find(providers=["Shared journal"], shared=[key]), [])
        grant("collaborators", True)
        self.assertEqual(self.find(providers=["Shared journal"]), [])
        [contribution] = self.find(providers=["Shared journal"], shared=[key])
        self.assertEqual(contribution["relation"], "mentioned")
        profile = self.save("Aster Finch", [contribution])
        grant("collaborators", False)
        [hidden] = self.desk.collaborator_records(profile)["contributions"]
        self.assertEqual(hidden["availability"], "unavailable")
        self.assertNotIn("quote", hidden)
