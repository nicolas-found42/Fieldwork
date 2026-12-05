import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_journal import DAY, STAMP, load

from desk import Desk


def fixtures():
    def note(identity, title, body, folder="docs"):
        return {
            "source_id": identity,
            "title": title,
            "body": body,
            "folder": folder,
            "modified_at": STAMP,
        }

    return {
        "Slack": [
            note(
                "discussion",
                "Repeated developer setup",
                "The manual setup step is repeated in each environment.",
            )
        ],
        "Meeting transcripts": [
            note(
                "talk",
                "Developer setup review",
                "Tess: The manual setup step repeats in each environment.",
                "meetings",
            )
        ],
        "Google Drive": [
            note(
                "checklist",
                "Setup checklist",
                "Supported environments include ARM64 and x64.",
            )
        ],
        "Asana": [
            note(
                "task",
                "Existing setup task",
                "Status: Open\nUpdate the manual setup checklist.",
            )
        ],
    }


class IdeasTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.desk = Desk(self.root, mode="workspace")
        self.groups = fixtures()
        self.ids = load(self.desk, self.groups)
        self.fields = {
            "title": "Repeated developer setup",
            "problem": "The setup steps repeat in each environment.",
            "notes": "I want to understand the supported environments first.",
            "evidence": [
                {"id": self.ids[key], "role": role, "confirmed": True, "connection": ""}
                for key, role in (
                    ("discussion", "observation"),
                    ("talk", "observation"),
                    ("checklist", "constraint"),
                    ("task", "related"),
                )
            ],
        }
        self.id = self.desk.idea_action({"action": "save_idea", "data": self.fields})[
            "id"
        ]

    def current(self, revision=None):
        return self.desk.idea_records(self.id, revision=revision)

    def act(self, action, **fields):
        return self.desk.idea_action(
            {
                "action": action,
                "id": self.id,
                "revision": self.current()["revision"],
                **fields,
            }
        )

    def checker(self):
        return next(
            row
            for row in self.current()["concepts"]
            if row["title"] == "Local preflight checker"
        )

    def test_links_alternatives_and_original_evidence_survive_revisions(self):
        self.assertFalse(self.desk.state()["online"])
        self.assertEqual(self.desk.state()["accounts"], {})
        pair = next(
            row
            for row in self.current()["link_candidates"]
            if {
                row["left"],
                row["right"],
            }
            == {self.ids["discussion"], self.ids["talk"]}
        )
        self.assertFalse(pair["confirmed"])
        self.act(
            "confirm_idea_link",
            data={
                **pair,
                "confirmed": True,
                "connection": "Related discussion covering the same preparation step.",
            },
        )
        self.act("propose_idea_options")
        current = self.current()
        self.assertEqual(len(current["concepts"]), 3)
        self.assertIsNone(current["chosen"])
        checker = self.checker()
        self.assertEqual(set(checker["motivation"]), set(self.ids.values()))
        self.assertEqual(checker["origin"], "rule-based proposal")
        self.act(
            "save_idea_concept",
            data={
                **checker,
                "concept": checker["id"],
                "questions": "Which operating systems must we support?",
            },
        )
        earlier = self.current()["revision"]
        self.act("choose_idea_concept", concept=checker["id"])
        self.groups["Slack"][0]["body"] = "The new setup already runs automatically."
        load(self.desk, self.groups)
        self.assertEqual(self.current()["evidence"][0]["availability"], "updated")
        self.act("recapture_idea_sources")
        self.assertEqual(
            self.current()["evidence"][0]["excerpt"],
            "The new setup already runs automatically.",
        )
        self.assertEqual(
            self.checker()["basis"][0]["excerpt"],
            "The manual setup step is repeated in each environment.",
        )
        self.act("review_idea")
        self.desk = Desk(self.root, mode="workspace")
        load(self.desk, self.groups)
        export = self.desk.idea_export(self.id, self.current()["revision"]).decode()
        self.assertIn("Which operating systems must we support?", export)
        self.assertIn("The manual setup step is repeated in each environment.", export)
        self.assertNotIn("The new setup already runs automatically.", export)
        self.assertIn("Related work · Asana", export)
        self.assertEqual(self.current(earlier)["concepts"][1]["id"], checker["id"])
        self.assertEqual(self.desk.state()["outbox"], [])

    def test_manual_concept_can_be_reviewed_offline_without_sources(self):
        self.act("save_idea", data={**self.fields, "evidence": []})
        self.act(
            "save_idea_concept",
            data={"title": "Manual idea", "approach": "Pair on the first setup."},
        )
        [concept] = self.current()["concepts"]
        self.assertEqual(concept["origin"], "author concept")
        self.assertEqual(concept["basis"], [])
        self.act("choose_idea_concept", concept=concept["id"])
        self.act("review_idea")
        self.assertIn(
            "Pair on the first setup.",
            self.desk.idea_export(self.id, self.current()["revision"]).decode(),
        )

    def test_local_model_proposals_require_valid_confirmed_source_ids(self):
        scope = {
            "title": "Quick checker",
            "approach": "Check prerequisites first.",
            "questions": "Which targets?",
            "motivation": [self.ids["discussion"]],
        }
        response = json.dumps(
            {"concepts": [scope, {**scope, "motivation": ["invented-source"]}]}
        )
        with patch("desk.generate", return_value=response) as model:
            self.act("generate_idea_options")
        prompt = json.loads(model.call_args.args[0]["prompt"])
        self.assertEqual(
            {row["id"] for row in prompt["confirmed_sources"]}, set(self.ids.values())
        )
        [concept] = self.current()["concepts"]
        self.assertEqual(concept["origin"], "local model proposal")
        self.assertEqual(concept["motivation"], [self.ids["discussion"]])
        self.assertIsNone(self.current()["chosen"])

    def test_concept_enters_shared_review_with_scoped_citations(self):
        self.act("propose_idea_options")
        self.act("choose_idea_concept", concept=self.checker()["id"])
        job = self.act("queue_idea_brief")["job"]
        for _ in range(25):
            if not self.desk.tick():
                break
        draft = self.desk.inspect_job(job)
        self.assertEqual(
            draft["stage"],
            "ready",
            (draft.get("issue"), draft.get("warnings"), draft.get("body")),
        )
        self.assertIn("Build a local read-only check", draft["body"])
        self.assertEqual({row["id"] for row in draft["pack"]}, set(self.ids.values()))
        self.assertEqual(self.desk.state()["outbox"], [])

    def test_ideas_use_only_their_own_grant_and_mask_derived_private_proposals(self):
        private = self.desk.journal_action(
            {
                "action": "save_journal",
                "data": {
                    "title": "Setup reflection",
                    "start": DAY,
                    "period": "day",
                    "zone": "UTC",
                    "prose": "A private setup detail concerns the cedar archive.",
                },
            }
        )["id"]

        def share(scope, allowed):
            self.desk.journal_action(
                {
                    "action": "share_journal",
                    "id": private,
                    "revision": self.desk.journal_records(private)["revision"],
                    "scope": scope,
                    "allowed": allowed,
                }
            )

        key = "journal-" + private
        share("chat", True)
        self.assertNotIn(key, {row["id"] for row in self.current()["choices"]})
        share("ideas", True)
        self.act(
            "save_idea",
            data={
                **self.fields,
                "evidence": [{"id": key, "role": "constraint", "confirmed": True}],
            },
        )
        self.act("propose_idea_options")
        self.assertIn("cedar archive", self.checker()["constraints"])
        share("ideas", False)
        self.assertTrue(all(row.get("masked") for row in self.current()["concepts"]))
        self.assertNotIn("cedar archive", str(self.current()))
